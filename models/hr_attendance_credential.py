from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class HrAttendanceCredential(models.Model):
    _name = 'hr.attendance.credential'
    _description = 'Employee Biometric Credential'
    _order = 'id desc'

    employee_id = fields.Many2one('hr.employee', required=True,
                                  ondelete='cascade', index=True)
    name = fields.Char(string='Device', default='Mobile')
    credential_id = fields.Char(required=True, index=True)
    public_key = fields.Char(required=True)
    sign_count = fields.Integer(default=0)
    transports = fields.Char()
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('credential_id_uniq', 'unique(credential_id)',
         'البصمة دي مسجلة بالفعل.'),
    ]

    @api.constrains('employee_id', 'active')
    def _check_one_active_per_employee(self):
        for rec in self.filtered('active'):
            if self.with_context(active_test=False).search_count([
                    ('employee_id', '=', rec.employee_id.id),
                    ('active', '=', True),
                    ('id', '!=', rec.id)]):
                raise ValidationError(_('الموظف عنده بصمة فعّالة بالفعل.'))