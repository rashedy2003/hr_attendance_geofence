from math import radians, sin, cos, asin, sqrt

from odoo import models, api, _
from odoo.exceptions import ValidationError


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    @staticmethod
    def _distance_m(lat1, lng1, lat2, lng2):
        lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
        a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
        return 6371000 * 2 * asin(sqrt(a))

    @api.constrains('check_in', 'check_out',
                    'in_latitude', 'in_longitude',
                    'out_latitude', 'out_longitude')
    def _check_inside_zone(self):
        for rec in self:
            company = rec.employee_id.company_id
            if not company.geo_radius or not company.geo_lat:
                continue
            checks = []
            if rec.in_latitude or rec.in_longitude:
                checks.append((rec.in_latitude, rec.in_longitude))
            if rec.out_latitude or rec.out_longitude:
                checks.append((rec.out_latitude, rec.out_longitude))
            for lat, lng in checks:
                d = self._distance_m(lat, lng, company.geo_lat, company.geo_lng)
                if d > company.geo_radius:
                    raise ValidationError(_("لا، أنت بره الشركة (على بعد %d متر).") % d)