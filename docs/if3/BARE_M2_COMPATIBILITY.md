# Bare M2 compatibility

The historical Bare M2 V2 source is `4b3f09545b8475b74c1ea145fa85c05313a1e36c`, tree `441c76110a2f2ecc7b5ea47f08428146d82fb969`, executable SHA-256 `af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223`. RF54 leaves that source, executable, evidence, tag and worktree intact.

The RF54 candidate with `--engine m2 --nlf-mode none --neighbor-mode legacy --anchor-mode legacy --if3-digest` is a derived compatibility build. It computes IF-3 alongside the full explicit legacy tuples. Feature-off reports and the derived build's original fields are compared against the frozen executable, and the added digest against the independent M0 set. The frozen binary cannot emit IF-4. Computing its digest offline is appropriate only for audit because it moves processing out of the measured interval. The official IF-5 engine inventory remains E1/E2.
