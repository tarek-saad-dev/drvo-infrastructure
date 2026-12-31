from odoo import fields, models


class XOrder(models.Model):
    _inherit = "x.order"

    thing_id = fields.Many2one("y.thing")

    def _hook(self):
        self.env["y.thing"].create({})
        return super()._hook()


class YThing(models.Model):
    _name = "y.thing"
    _description = "Thing"
