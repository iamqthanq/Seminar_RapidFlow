# Chuẩn bị qualification Kaggle CPU

Trạng thái `PREPARED_NOT_RUN`. Upload ZIP dưới dạng input riêng của nhóm. Thay `TEAM_DATASET` bằng tên input. Bắt buộc so SHA-256 với biên bản RF69-R1 nhận qua kênh riêng trước khi giải nén; nếu không khớp thì dừng.

```bash
printf '%s  %s\n' EXPECTED_SHA256 /kaggle/input/TEAM_DATASET/RapidFlow_E2_C1_Final_Handoff_R1.zip | sha256sum --strict -c -
unzip -q /kaggle/input/TEAM_DATASET/RapidFlow_E2_C1_Final_Handoff_R1.zip -d /kaggle/working/rf69-extract
cd /kaggle/working/rf69-extract/RapidFlow_E2_C1_Final_Handoff
sha256sum --quiet -c SHA256SUMS
chmod u+x bin/rapidflow_apx_native
python3 -B scripts/qualify_samples.py /kaggle/working/rf69-samples
python3 -B scripts/check_admission.py . /kaggle/working/rf69-samples /kaggle/working/rf69-controls.json
```

Gói dùng Python 3, GNU time, coreutils timeout, util-linux prlimit và ldd. `environment.json` ghi OS, CPU, kiến trúc, RAM, Python, stack và shared libraries. Báo cáo JSON, RSS, interval monotonic, process caps và hash từng mẫu nằm trong thư mục kết quả. Thay EXPECTED_SHA256 bằng digest thật đã nhận. Giữ cả receipt để xác nhận môi trường đích, active C1, tuple set, digest và resource failure.

Nếu executable RF65 không tương thích, cung cấp hai Git repo đã có các object theo pin, qua nguồn nhóm cho phép. Dùng exact RF65 source và upstream. Trường hợp thiếu toolchain hoặc OpenSSL development là blocker môi trường.

```bash
bash build/build_rf65.sh /path/to/Seminar_RapidFlow /path/to/RapidFlow /kaggle/working/rf69-rebuild
python3 -B scripts/qualify_samples.py --rebuild-dir /kaggle/working/rf69-rebuild /kaggle/working/rf69-rebuilt-samples
```

Build một job và lưu compiler, CMake, flags, dependencies và SHA-256 riêng. Kết quả build có thể khác byte với RF65 Release A/B. Các lệnh chỉ dùng mẫu bounded. Qualification local không xác nhận Kaggle hay cấp quyền chạy official.

Sau khi có một bản giải nén kiểm chứng để lấy script, có thể tái chạy toàn bộ workflow bằng `bash kaggle/qualify_cpu.sh ZIP EXPECTED_SHA256 NEW_OUTPUT`. Digest truyền vào lấy từ biên bản bàn giao qua kênh riêng. Script xác minh ZIP, giải nén mới, đối soát manifest và chạy cả hai bộ kiểm tra.
