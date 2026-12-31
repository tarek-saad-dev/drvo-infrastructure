from odoo import fields, models
from odoo.exceptions import UserError


class XOrder(models.Model):
    _name = "x.order"
    _description = "Order"

    partner_id = fields.Many2one("res.partner")
    line_ids = fields.One2many("x.order.line", "order_id")

    def action_confirm(self):
        """Confirm the order."""
        for order in self:
            if not order.partner_id:
                raise UserError("no partner")
        self.write({"state": "done"})
        self._hook()
        self.line_ids._line_hook()
        return True

    def _hook(self):
        """Extension point."""


class XOrderLine(models.Model):
    _name = "x.order.line"
    _description = "Line"
    order_id = fields.Many2one("x.order")

    def _line_hook(self):
        return True
