# RapidFlow E2 C1 · Bàn giao nhóm

Bản bàn giao RF69-R1: verifier đã kiểm tra thêm nhận dạng query, trạng thái graph/codec sau commit hoặc rollback và tổng số nghiệm. Executable đề xuất freeze là RF65 Release A/B, Linux x86-64. Xem `RELEASE_IDENTITY.json` và `BUILD_IDENTITY.json` để lấy hash và dependencies. Dùng thư mục kết quả mới ngoài package.

```bash
sha256sum --quiet -c SHA256SUMS
ldd bin/rapidflow_apx_native
bin/rapidflow_apx_native --help
python3 -B scripts/qualify_samples.py /tmp/rf69-samples
python3 -B scripts/check_admission.py . /tmp/rf69-samples /tmp/rf69-controls.json
```

Verifier tính lại tập tuple bằng M0 và digest bằng IF-3 reference. Bảy invocation RF65 bao phủ JSON, raw, managed, Unicode/typed, cập nhật qua ngưỡng, cập nhật giữ nguyên phía ngưỡng và work-budget failure có chủ đích. RF69 thêm một mẫu `TYPED_MIX` từ RF65 để phân biệt nhãn số 0 và chuỗi "0" trong cùng workload.

```bash
c1=(--engine m2 --anchor-mode dm-b --frontier-order legacy --candidate-validation legacy --nlf-mode none --neighbor-mode legacy)
bin/rapidflow_apx_native "${c1[@]}" --execution-purpose correctness --resource-policy full --if3-digest --workload examples/T3_k1_rev/workload.json --output /tmp/e2-correct.json
bin/rapidflow_apx_native "${c1[@]}" --execution-purpose performance --resource-policy full --workload examples/T3_k1_rev/workload.json --output /tmp/e2-performance.json
bin/rapidflow_apx_native "${c1[@]}" --execution-purpose diagnostic --resource-policy full --if3-digest --workload examples/T3_k1_rev/workload.json --output /tmp/e2-diagnostic.json
bin/rapidflow_apx_native "${c1[@]}" --execution-purpose correctness --resource-policy full --if3-digest -d examples/SPARSE_RAW_rev/data.graph -q examples/SPARSE_RAW_rev/query.graph -u examples/SPARSE_RAW_rev/stream.update -k 0 --output /tmp/e2-raw.json
managed=(examples/SPARSE_RAW_rev/dataset/runs/*/manifest.json)
bin/rapidflow_apx_native "${c1[@]}" --execution-purpose correctness --resource-policy full --if3-digest --manifest "${managed[0]}" --output /tmp/e2-managed.json
```

- JSON có `case_id`, `initial_graph`, `query`, `updates` và `k`. Graph chứa vertices `id,label` và edges `u,v,label`. Updates lưu `op,u,v,label`. JSON hỗ trợ signed ID, nhãn số và chuỗi Unicode phân biệt kiểu.
- Raw nhận signed int64 ID và nhãn. Graph khai báo `v ID LABEL` trước record `e U V LABEL` sử dụng đỉnh đó. Stream dùng `e U V LABEL` để thêm và `-e U V LABEL` để xóa. Định dạng upstream có header hoặc phép đổi vertex có thể cần adapter.
- Managed cần giữ nguyên manifest, ID ngoài, typed codec, cây đường dẫn tương đối và hash. Dùng artifact IF-2 do nhóm đăng ký khi có dữ liệu đích. Mẫu package dùng namespace fixture.

Correctness cung cấp ordered tuples và snapshot, profiling OFF. Performance có profiling OFF và giảm snapshot chẩn đoán. Diagnostic bật profiling. Dùng `--if3-digest` khi cần digest native và so với reference. Kiểm tra requested/effective C1. DM-B fallback là trạng thái riêng.

Kiểm tra exit, `status`, `error_category`, `execution` và commit status. Precommit abort không xuất digest thành công. Lỗi delivery sau commit có thể giữ trạng thái đã commit. Timeout, OOM hoặc prefix không đạt complete. Digest đúng của prefix chỉ chứng minh dữ liệu đã digest. Native loop wall khác tổng `t_step_ns` của các bước hoàn thành trong IF-4. FULL là tên native policy. Process caps của smoke nằm trong receipt, còn official envelope được xác nhận riêng.

Dùng `bash build/build_rf65.sh SEMINAR_GIT_REPO UPSTREAM_GIT_REPO NEW_BUILD_OUTPUT`. Script lấy exact tree RF65 và upstream từ Git, giữ license notices trong source extraction, build một job và xuất hash mới. Cần GCC/C++17, CMake, GNU binutils và OpenSSL Crypto development headers. `CMAKE_BIN` cho phép chọn CMake có sẵn. Chạy `python3 -B scripts/qualify_samples.py --rebuild-dir NEW_BUILD_OUTPUT NEW_SAMPLE_OUTPUT` cho candidate mới. ZIP RF65 nguyên bản nằm trong `evidence_index/`.

[IF-3 và IF-4/5](interfaces/e2_interfaces.md) · [Kaggle CPU](kaggle/README_VI.md)
