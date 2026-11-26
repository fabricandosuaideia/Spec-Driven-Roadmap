# Pauta Constitution

## Our own principles

### Votes are counted on read

A vote count MUST be computed by aggregation when it is read (decided 2026-06-02). A cached counter MUST NOT be added: the pilot's write volume is trivial and a counter is one more thing to reconcile.

### Outbound e-mail uses the existing relay

Outbound e-mail MUST go through the SMTP relay that sign-up already requires (decided 2026-07-18). A provider SDK MUST NOT be compiled into the container.

**Version**: 1.0.0 | **Ratified**: 2026-07-18 | **Last Amended**: 2026-07-18
