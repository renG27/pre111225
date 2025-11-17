# -*- coding: utf-8 -*-
from odoo import api, fields, models

class PurchaseRequestLine(models.Model):
    _inherit = "purchase.request.line"

    # =================================================================
    # START: NEW/MODIFIED FIELDS
    # =================================================================

    # 1. This is your new "PO Qty (Done)" field.
    # It tracks only confirmed/done POs.
    po_qty_done = fields.Float(
        string="PO Qty (Done)",
        compute="_compute_new_quantities",
        store=True,
        digits="Product Unit of Measure",
    )

    # 2. This is your new "Qty in RFQ" field.
    # It tracks only draft RFQs (and ignores 'cancel').
    qty_in_rfq = fields.Float(
        string="Qty in RFQ",
        compute="_compute_new_quantities",
        store=True,
        digits="Product Unit of Measure",
    )

    # 3. We override the original 'purchased_qty' field.
    # This is for "sync" / compatibility.
    # We make it equal our new 'po_qty_done' field.
    purchased_qty = fields.Float(
        string="Purchased Qty", # We keep the original string
        compute="_compute_purchased_qty_override",
        store=True,
    )

    # 4. We override 'qty_not_purchased'.
    # It now calculates the *true* remaining quantity.
    qty_not_purchased = fields.Float(
        string="Qty Not in RFQ/PO",
        compute="_compute_qty_not_purchased",
        store=True,
        digits="Product Unit of Measure",
    )

    # 5. We override 'purchase_state' to add 'partially'
    # and make it stored.
    purchase_state = fields.Selection(
        string="Purchase Status",
        compute="_compute_purchase_state",
        selection=[
            ('draft', 'Draft'),
            ('sent', 'Sent'),
            ('to approve', 'To Approve'),
            ('partially', 'Partially Ordered'), # <-- OUR NEW STATE
            ('purchase', 'Purchase Order'), # This is 'Locked'
            ('done', 'Done'),
            ('cancel', 'Cancel'),
        ],
        store=True, # Must be stored for our logic
    )

    # =================================================================
    # END: NEW/MODIFIED FIELDS
    # =================================================================


    # =================================================================
    # START: COMPUTE METHODS (THE "SYNC" LOGIC)
    # =================================================================

    @api.depends(
        "purchase_request_allocation_ids.requested_product_uom_qty",
        "purchase_request_allocation_ids.purchase_line_id.state",
    )
    def _compute_new_quantities(self):
        """
        Calculates both new quantity fields in one loop for efficiency.
        This is the core logic for the "PR 0012" scenario.
        """
        # States for confirmed/done POs
        purchased_states = ["purchase", "done"]
        # States for draft RFQs (ignores 'cancel')
        pending_states = ["draft", "sent", "to approve"]
        
        for line in self:
            temp_po_qty_done = 0.0
            temp_qty_in_rfq = 0.0
            for allocation in line.purchase_request_allocation_ids:
                if allocation.purchase_line_id.state in purchased_states:
                    temp_po_qty_done += allocation.requested_product_uom_qty
                elif allocation.purchase_line_id.state in pending_states:
                    temp_qty_in_rfq += allocation.requested_product_uom_qty
            
            line.po_qty_done = temp_po_qty_done
            line.qty_in_rfq = temp_qty_in_rfq

    @api.depends("po_qty_done")
    def _compute_purchased_qty_override(self):
        """
        This syncs our new field back to the original 'purchased_qty'
        for compatibility with the base 'purchase_request' module.
        """
        for line in self:
            line.purchased_qty = line.po_qty_done

    @api.depends("product_qty", "po_qty_done", "qty_in_rfq")
    def _compute_qty_not_purchased(self):
        """
        Calculates the quantity that has not yet been ordered.
        (e.g., 5 - 0 - 3 = 2 remaining)
        """
        for line in self:
            remaining = line.product_qty - line.po_qty_done - line.qty_in_rfq
            line.qty_not_purchased = max(0.0, round(remaining, 5))

    @api.depends(
        "product_qty",
        "po_qty_done",
        "qty_in_rfq",
        "purchase_request_allocation_ids.purchase_line_id.state",
    )
    def _compute_purchase_state(self):
        """
        Calculates the line's status based on our new, accurate quantities.
        This is the logic that makes the line "smart".
        """
        # Get parent PRs to check at the end
        parent_requests = self.mapped('request_id')

        for rec in self:
            temp_purchase_state = "draft" # Default state

            # We have confirmed POs for the full quantity or more
            if rec.po_qty_done >= rec.product_qty:
                purchase_lines = rec.purchase_request_allocation_ids.mapped(
                    "purchase_line_id"
                ).filtered(lambda l: l.state in ['purchase', 'done'])
                
                # Check if ALL linked, *relevant* PO lines are 'done'
                if purchase_lines and all(po_line.state == "done" for po_line in purchase_lines):
                    temp_purchase_state = "done"
                else:
                    # Otherwise, if any are still just 'purchase', the state is 'purchase'
                    temp_purchase_state = "purchase"
            
            # We have *some* activity (draft or confirmed) but not enough
            # (e.g., po_qty_done=0, qty_in_rfq=3)
            elif rec.po_qty_done > 0 or rec.qty_in_rfq > 0:
                temp_purchase_state = "partially"
            
            # No activity at all
            else:
                temp_purchase_state = "draft"
            
            rec.purchase_state = temp_purchase_state

        # =================================================================
        # START: "DONE" SYNC LOGIC (This is the fix from PR00101)
        # =================================================================
        # After all lines are computed, check the parents
        for pr in parent_requests:
            # If the PR is already done, rejected, or still in draft, skip it
            if pr.state in ('done', 'reject', 'draft'):
                continue
            
            # Check if all lines are now 'done' or 'cancel'
            if all(
                line.purchase_state in ("done", "cancel") 
                for line in pr.line_ids
            ):
                # If yes, write the 'done' state to the parent PR
                pr.sudo().write({'state': 'done'})
        # =================================================================
        # END: "DONE" SYNC LOGIC
        # =================================================================

    # We keep this compute method from the original module as it's
    # still needed for the UI.
    @api.depends("purchase_request_allocation_ids.purchase_line_id")
    def _compute_purchase_lines(self):
        """
        Populates the 'purchase_lines' field from the allocations.
        """
        for rec in self:
            rec.purchase_lines = rec.purchase_request_allocation_ids.mapped(
                "purchase_line_id"
            )