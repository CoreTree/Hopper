"""A generated Terraform resource."""
from __future__ import annotations


class Entry:
    """One Terraform resource ready to be written."""

    def __init__(self, tf_type, label, body, import_id, service):
        self.tf_type, self.label, self.body = tf_type, label, body
        self.import_id, self.service = import_id, service

    @property
    def address(self):
        return f"{self.tf_type}.{self.label}"
