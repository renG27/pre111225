# -*- coding: utf-8 -*-
from odoo import api, fields, models

class PurchaseRequest(models.Model):
    _inherit = "purchase.request"

    # This file is now empty on purpose.
    # We are forcing the state changes from the line and wizard,
    # not using a compute method on the header, which we proved fails.