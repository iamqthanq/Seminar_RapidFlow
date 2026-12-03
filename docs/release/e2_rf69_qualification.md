# RF69 · Qualification và bàn giao (historical original)

Bản portable verifier và ZIP hiện hành đã được thay thế bởi [RF69-R1](e2_rf69_r1_closure.md). Các hash và kết quả bên dưới là lịch sử RF69 gốc, được giữ nguyên để truy vết.

`E2_FINAL_HANDOFF_STATUS = READY_FOR_INDEPENDENT_REVIEW`
`KAGGLE_QUALIFICATION_STATUS = PREPARED_NOT_RUN`
`E2_FINAL_CONFIGURATION_FROZEN = false`
`OFFICIAL_MEASUREMENT_AUTHORIZED = false`
`REAL_E1_E2_PAIR_VERIFIED = false`
`PRODUCTION_SOURCE_CHANGED = false`
`E2_NOVELTY_PROVEN = false`

## Artifact và kết quả

| Mục | Giá trị |
|---|---|
| ZIP | `RapidFlow_E2_C1_Final_Handoff.zip` |
| Số byte | 1.328.485 |
| SHA-256 | `b9436dfe927f03b2489b76f3aeb87abbcd9d9d8b5d7ad6ef68235225474a14db` |
| Package SHA256SUMS | 39 entries, `2061868057caf3043bf73ff039f42dd8c0ed264e424c7126d4f1d5510ef5248b` |
| Primary binary | RF65 A/B `7881fecc37b99803765a2cf875c09c4e4e1c0f66688ba3102c32dd09913bfb29` |
| Local rebuild candidate | Pinned RF65 source, `c113306493e10a666ba1205b8b668ba62cbf1c76db54d26b13c3a1564e9c2a32` |
| Evidence root | `~/Desktop/RapidFlow_RF69_Evidence_20261203_222035_ECJzU1` |

Fresh extraction đạt sáu kết quả thành công và một work-budget failure exit 4 đúng dự kiến từ bộ bảy mẫu RF65. Mẫu bổ sung `TYPED_MIX` của RF69 đạt trên cùng verifier, phân biệt số 0 và chuỗi “0”. Kết quả kiểm toán gồm tọa độ query, tuple set có thứ tự, digest M0 độc lập, hướng/ID cập nhật, publication, rollback và prefix/suffix work-budget. Candidate rebuild từ source pin chạy một build job rồi đạt cùng tám nghĩa vụ. Rebuild giữ SHA riêng và executable RF65 gốc vẫn nằm trong package.

11 negative controls bị từ chối đúng dự kiến. Bộ kiểm tra bao gồm binary và input sai hash, cấu hình sai, frontier hoặc validation ngoài C1, digest version sai, active/fallback sai và incomplete completion, cùng duplicate tuple. Các control sửa bản sao receipt hoặc report, giữ dữ liệu gốc.

Original IF-3 handoff qua manifest 134 mục. IF-4/IF-5 gốc được đối chiếu giữa ZIP độc lập và bản nằm trong IF-3. Fresh fixture replay xác minh provenance, digest parity, hoàn thành và schema. Chín supplemental bound-mode rejections đạt. `resource_qualified=false` trong fixture uncapped. Các receipt thuộc `interfaces-replay/` và `interface-scope.json`.

## Tái lập

Từ worktree RF69, dùng output mới. Các lệnh phát sinh native samples cục bộ. Full RF67 lịch sử được giữ read-only.

```bash
ZIP="$HOME/Desktop/RapidFlow_E2_C1_Final_Handoff.zip"
DIGEST=b9436dfe927f03b2489b76f3aeb87abbcd9d9d8b5d7ad6ef68235225474a14db
bash scripts/rf69/qualify_cpu.sh "$ZIP" "$DIGEST" NEW_EXTRACT_RESULTS
bash scripts/reproduce_e2_final_qualification.sh interfaces "$RF65_EVIDENCE" NEW_INTERFACE_RESULTS
bash scripts/rf69/build_rf65.sh "$PWD" "$UPSTREAM_REPOSITORY" NEW_RF65_BUILD
python3 -B NEW_EXTRACT_RESULTS/extract/RapidFlow_E2_C1_Final_Handoff/scripts/qualify_samples.py --rebuild-dir NEW_RF65_BUILD NEW_REBUILD_RESULTS
```

`RF65_EVIDENCE` trỏ đến archive RF65 và `UPSTREAM_REPOSITORY` đến Git repo gốc có object đã ghim. Để lắp lại gói từ RC nguyên bản, dùng lệnh sau. ZIP tạo lại có thể khác metadata archive. Đối chiếu manifest nội dung và binary thay cho giả định ZIP bitwise reproducibility.

```bash
python3 -B scripts/rf69/make_package.py "$RF65_EVIDENCE/RapidFlow_E2_RC_RF65_141b9e3.zip" NEW_PACKAGE_DIRECTORY NEW_PACKAGE.zip
```

Bản đã chạy là Linux x86-64 với glibc 2.39 và OpenSSL `libcrypto.so.3`. Các chứng cứ về Kaggle, dữ liệu IF-2 mục tiêu, real E1/E2, đồng thuận resource envelope, quyền official và manager acceptance vẫn mở. [Decision record](e2_final_freeze_decision.md) · [Acceptance](e2_rf69_acceptance.csv)
