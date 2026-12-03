# RF65 release-candidate identity

| Item | Value |
|---|---|
| Built source | `141b9e3d3b55db20b95070a88e543d3cb260baa4` |
| Built tree | `8194355b29d463c50a2d3b35d6d399122bbec701` |
| RapidFlow source | `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1` |
| Release A and B SHA-256 | `7881fecc37b99803765a2cf875c09c4e4e1c0f66688ba3102c32dd09913bfb29` |
| ASan/UBSan SHA-256 | `a3b332682fcd70db04fba69e98fd5cdc0fe55cf9a43baaebda523c8384b5526a` |
| Configuration | C1 DM-B Legacy, M2, NLF none, legacy neighbor and candidate validation |
| Digest | `if3-siphash24-le-v1` |
| RC archive | `RapidFlow_E2_RC_RF65_141b9e3.zip` |
| Archive SHA-256 | `29b9deed67ca50e9b067751a33602d2db8320e0c7115f9d6964187665e9c7d25` |
| Package manifest | 23 files, SHA-256 `9a3df00f29ea7583fba6a9d512b65ecdcc960372eafd32e8ac459bb91efa7b5a` |
| Scope | Local Linux x86-64, runtime-library dependencies recorded, JSON/raw/managed and IF-4/IF-5 fixtures |

The RF65 documentation commit records verification of the pinned build. The executable was built from the integration commit shown above. The package is a standalone release candidate for independent review. Its run scripts require the target system's libraries, Python 3 and a compatible Linux environment. The managed sample uses relative paths, including its converter source provenance.
