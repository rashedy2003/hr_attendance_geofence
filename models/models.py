from odoo import models, fields


class ResCompany(models.Model):
    _inherit = 'res.company'

    geo_lat = fields.Float(string='Latitude', digits=(10, 7))
    geo_lng = fields.Float(string='Longitude', digits=(10, 7))
    geo_radius = fields.Integer(string='Radius (m)', default=100)