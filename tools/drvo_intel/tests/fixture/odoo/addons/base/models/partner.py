from odoo import fields, models


class ResPartner(models.Model):
    _name = "res.partner"
    _description = "Contact"
    _explanation = "A person or company."
    name = fields.Char()
