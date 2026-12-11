"""Proactive secretary: morning brief, quiet check-ins, commitments and standing rules.

Checks are deterministic and cost no model tokens. A model is only woken when
there is something new for the owner (see ``checkin``), and then only to write
one short message.
"""
