# IF-3, IF-4 và IF-5 trong RF69

| Artifact gốc | SHA-256 |
|---|---|
| `BAN_GIAO_IF3_FINAL_20261202.zip` | `b0b4fabca847cbf20998a79c08bebe82610539ccd24d6127698ea082c92d0bb3` |
| `ban_giao_IF4_IF5.zip` | `844f1ad1421a978cad77c3c31cab961258a76789b7935e91fe27284da76b53e1` |

Lấy hai ZIP qua kênh nhóm. Bản IF-4/5 nằm trong ZIP IF-3 có cùng hash với ZIP độc lập. Gói RF69 mang hợp đồng repo, IF-3 reference và các pin. IF-3 kiểm tra event kind, full ordered coordinates theo query gốc, signed external IDs, quy tắc chống duplicate và publication. Suite mẫu tính lại digest từ M0.

IF-4 bound fixture giữ active DM-B, C1 và admission hiện hành. Fallback và optional modes bị loại. IF-5 fixture ledger kiểm provenance và completion trong phạm vi fixture. Digest đúng của prefix không xác lập complete result. Resource fixture uncapped có phạm vi riêng. E1 fixture dùng generator; real E1/E2, IF-2 production namespace, common resource envelope và official authorization vẫn mở.

Từ worktree RF69, dùng RF65 evidence đã xác minh và một output mới.

```bash
bash scripts/reproduce_e2_final_qualification.sh interfaces "$RF65_EVIDENCE" NEW_INTERFACE_OUTPUT
```

Xem `IF3_CONTRACT.md`, `E2_INTEGRATION_GUIDE.md` và `IF4_PROVENANCE.md` cùng thư mục.
