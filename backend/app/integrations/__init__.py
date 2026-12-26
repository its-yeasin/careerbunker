"""Job-source integrations.

Every source is a :class:`app.integrations.base.SourceAdapter` registered in
:mod:`app.integrations.registry`.  Adapters only use public, documented feeds /
APIs (or the user's own mailbox) and return :class:`NormalizedJob` objects;
persistence, de-duplication and per-user attachment live in
:mod:`app.services.jobs`.
"""
