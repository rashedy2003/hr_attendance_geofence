import json
import logging

from odoo import http, _
from odoo.http import request

from webauthn import (generate_registration_options,
                      verify_registration_response,
                      generate_authentication_options,
                      verify_authentication_response,
                      options_to_json)
from webauthn.helpers import bytes_to_base64url, base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, AuthenticatorAttachment,
    ResidentKeyRequirement, UserVerificationRequirement,
    PublicKeyCredentialDescriptor)

_logger = logging.getLogger(__name__)

MAX_ACCURACY = 150 # متر (لو بتجرب على اللاب كبّره مؤقتاً وارجّعه قبل الموبايل)


def _rp():
    host = request.httprequest.host
    return host.split(':')[0], 'https://' + host


def _active_creds(emp):
    return request.env['hr.attendance.credential'].sudo().search(
        [('employee_id', '=', emp.id), ('active', '=', True)])


class MobileAttendance(http.Controller):

    @http.route('/attendance/mobile', type='http', auth='user')
    def mobile_page(self, **kw):
        employee = request.env.user.employee_id
        return request.render('hr_attendance_geofence.mobile_page', {
            'employee': employee,
        })

    # ------------------------------------------------------------------
    # WebAuthn: التحقق من البصمة (Authentication) - الخطوة الأولى
    # ------------------------------------------------------------------
    @http.route('/attendance/webauthn/auth/options', type='json', auth='user')
    def webauthn_auth_options(self, **kw):
        emp = request.env.user.employee_id
        if not emp:
            return {'ok': False, 'message': _('اليوزر مش مربوط بموظف.')}
        creds = _active_creds(emp)
        if not creds:
            return {'ok': False, 'need_register': True,
                    'message': _('لازم تسجل بصمتك الأول، اضغط "تسجيل بصمتي".')}
        rp_id, _origin = _rp()
        options = generate_authentication_options(
            rp_id=rp_id,
            allow_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
                for c in creds],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        request.session['webauthn_auth_challenge'] = bytes_to_base64url(options.challenge)
        return {'ok': True, 'options': json.loads(options_to_json(options))}

    # ------------------------------------------------------------------
    # تسجيل الحضور/الانصراف: بصمة + GPS في طلب واحد
    # ------------------------------------------------------------------
    @http.route('/attendance/punch', type='json', auth='user')
    def punch(self, latitude=None, longitude=None, accuracy=None,
              credential=None, **kw):
        employee = request.env.user.employee_id
        if not employee:
            return {'ok': False, 'message': _('اليوزر مش مربوط بموظف.')}

        # التحدي يُستخدم مرة واحدة فقط (بيتمسح حتى لو الطلب فشل)
        challenge = request.session.pop('webauthn_auth_challenge', None)

        if latitude is None or longitude is None:
            return {'ok': False, 'message': _('مفيش إحداثيات.')}
        if accuracy is None:
            return {'ok': False, 'message': _('دقة الموقع مش متاحة، جرّب تاني.')}
        if accuracy > MAX_ACCURACY:
            return {'ok': False,
                    'message': _('دقة الموقع ضعيفة (%d م)، جرّب تاني بره أو شغّل GPS.') % accuracy}
        if not credential or not challenge:
            return {'ok': False,
                    'message': _('لازم تتحقق بالبصمة الأول، جرّب تاني.')}

        # 1) التحقق من البصمة
        cred_rec = request.env['hr.attendance.credential'].sudo().search([
            ('credential_id', '=', credential.get('id')),
            ('employee_id', '=', employee.id),
            ('active', '=', True)], limit=1)
        if not cred_rec:
            return {'ok': False, 'message': _('البصمة دي مش مسجلة لحسابك.')}
        rp_id, origin = _rp()
        try:
            verification = verify_authentication_response(
                credential=json.dumps(credential),
                expected_challenge=base64url_to_bytes(challenge),
                expected_rp_id=rp_id,
                expected_origin=origin,
                credential_public_key=base64url_to_bytes(cred_rec.public_key),
                credential_current_sign_count=cred_rec.sign_count,
                require_user_verification=True,
            )
        except Exception:
            _logger.exception('WebAuthn authentication failed')
            return {'ok': False, 'message': _('فشل التحقق من البصمة.')}
        cred_rec.write({'sign_count': verification.new_sign_count})

        # 2) فحص النطاق الجغرافي
        company = employee.company_id
        if company.geo_radius and company.geo_lat:
            dist = request.env['hr.attendance']._distance_m(
                latitude, longitude, company.geo_lat, company.geo_lng)
            if dist > company.geo_radius:
                return {'ok': False,
                        'message': _('لا، أنت بره الشركة (على بعد %d متر).') % dist}

        # 3) تسجيل الحضور/الانصراف
        emp = employee.sudo()
        try:
            result = emp._attendance_action_change({})
        except Exception as e:
            return {'ok': False, 'message': getattr(e, 'name', None) or str(e)}

        emp.invalidate_recordset(['attendance_state'])
        state = emp.attendance_state
        prefix = 'in' if state == 'checked_in' else 'out'

        # كتابة الإحداثيات على سجل الحضور بإيدينا
        attendance = result if result else request.env['hr.attendance'].sudo().search(
            [('employee_id', '=', emp.id)], order='check_in desc', limit=1)
        attendance.sudo().write({
            prefix + '_mode': 'systray',
            prefix + '_latitude': latitude,
            prefix + '_longitude': longitude,
            prefix + '_ip_address': request.httprequest.remote_addr,
            prefix + '_browser': request.httprequest.user_agent.browser,
        })

        if state == 'checked_in':
            return {'ok': True, 'state': 'in',
                    'message': _('أهلاً بيك مستر %s') % employee.name}
        return {'ok': True, 'state': 'out',
                'message': _('مع السلامة يا %s') % employee.name}

    # ------------------------------------------------------------------
    # WebAuthn: تسجيل البصمة (Registration) - بصمة واحدة فقط لكل موظف
    # ------------------------------------------------------------------
    @http.route('/attendance/webauthn/register/options', type='json', auth='user')
    def webauthn_register_options(self, **kw):
        user = request.env.user
        emp = user.employee_id
        if not emp:
            return {'ok': False, 'message': _('اليوزر مش مربوط بموظف.')}
        if _active_creds(emp):
            return {'ok': False,
                    'message': _('عندك بصمة مسجلة بالفعل. اطلب من HR يمسحها لو عايز تغيرها.')}
        rp_id, _origin = _rp()
        existing = request.env['hr.attendance.credential'].sudo().with_context(
            active_test=False).search([('employee_id', '=', emp.id)])
        options = generate_registration_options(
            rp_id=rp_id,
            rp_name='Attendance',
            user_id=str(emp.id).encode(),
            user_name=user.login,
            user_display_name=emp.name,
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
                for c in existing],
            authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=AuthenticatorAttachment.PLATFORM,
                resident_key=ResidentKeyRequirement.DISCOURAGED,
                user_verification=UserVerificationRequirement.REQUIRED),
        )
        request.session['webauthn_reg_challenge'] = bytes_to_base64url(options.challenge)
        return {'ok': True, 'options': json.loads(options_to_json(options))}

    @http.route('/attendance/webauthn/register/verify', type='json', auth='user')
    def webauthn_register_verify(self, credential=None, device_name=None, **kw):
        emp = request.env.user.employee_id
        if not emp or not credential:
            return {'ok': False, 'message': _('بيانات ناقصة.')}
        # التحدي يُستخدم مرة واحدة فقط
        challenge = request.session.pop('webauthn_reg_challenge', None)
        if not challenge:
            return {'ok': False, 'message': _('انتهت صلاحية الطلب، جرّب تاني.')}
        if _active_creds(emp):
            return {'ok': False, 'message': _('عندك بصمة مسجلة بالفعل.')}
        rp_id, origin = _rp()
        try:
            verified = verify_registration_response(
                credential=json.dumps(credential),
                expected_challenge=base64url_to_bytes(challenge),
                expected_rp_id=rp_id,
                expected_origin=origin,
                require_user_verification=True,
            )
        except Exception:
            _logger.exception('WebAuthn registration failed')
            return {'ok': False, 'message': _('فشل التحقق من البصمة.')}

        transports = (credential.get('response') or {}).get('transports') or []
        request.env['hr.attendance.credential'].sudo().create({
            'employee_id': emp.id,
            'name': (device_name or 'Mobile')[:64],
            'credential_id': bytes_to_base64url(verified.credential_id),
            'public_key': bytes_to_base64url(verified.credential_public_key),
            'sign_count': verified.sign_count,
            'transports': ','.join(transports),
        })
        return {'ok': True, 'message': _('تم تسجيل البصمة بنجاح ✅')}