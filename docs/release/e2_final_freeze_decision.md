# RF69 · Đề xuất freeze E2

Đề xuất `E2_C1_DM_B_LEGACY` với executable Release A/B của RF65. Trạng thái `PROPOSED_FOR_FINAL_FREEZE`. Manager quyết định freeze sau independent review.

## Bài toán và cấu hình

Trong D-R, một kết quả là ánh xạ đơn ánh từ đỉnh query sang các đỉnh dữ liệu có nhãn tương thích. Một cạnh query được tính missing nếu cạnh dữ liệu tương ứng vắng mặt hoặc sai nhãn. Edge Recall là `(m - missing) / m` với `m` là số cạnh query. Điều kiện `0 <= k < lambda(Q)` bảo đảm phần cạnh query còn lại liên thông khi có tối đa k cạnh missing. Các cạnh thừa của đồ thị dữ liệu được phép. ENTERED là ánh xạ mới thỏa budget sau cập nhật. EXITED là ánh xạ vừa rời budget. Mỗi tuple giữ thứ tự tọa độ query gốc và ID ngoài. Thay đổi điểm số mà vẫn ở cùng phía ngưỡng không phát sinh sự kiện.

Bare M2 tìm trực tiếp các lần vượt biên. RTT-01 xây orbit có kiểu và witness đảo. RTT-02 dùng DM-B tìm ở anchor đại diện rồi mở rộng đủ tuple gốc. C1 bật ba phần đó với legacy frontier, legacy validation, NLF none và legacy neighbor. IF-3 dùng `if3-siphash24-le-v1`.

RTT-03 Static và RTT-04 ORDER-C đổi frontier order. RTT-05 FCM đổi cách kiểm tra ứng viên và giữ traversal của selector tương ứng. Hybrid H3 dùng Static với tối đa hai frontier đủ điều kiện, rồi dùng effective degree và static rank khi có ít nhất ba. Các chế độ này giữ vai trò optional hoặc nghiên cứu. Binary RF65 đã tồn tại trước ORDER-H.

## Căn cứ

RF63 tìm được lợi ích cấu trúc của DM-B trên query đối xứng. Trong 408 so sánh có 45 lợi ích theo scope, 363 inconclusive và không có regression nhất quán theo quy tắc gốc. Counter DFS, candidate và lookup mô tả công việc tìm kiếm. Wall time và stream time được đánh giá bằng các cặp đo riêng.

RF67 kiểm tra 17 arm. Screening chọn B0/C1/C3/C6. C3 và C6 mỗi arm có lợi ở 1/8 confirmation và 2/16 holdout, với 1/16 regression và 13/16 inconclusive trên holdout. Tỷ lệ stream C3/C6 so với C1 là 0,137/0,128 trên hub-scale, khoảng 0,015/0,015 trên holdout 02, 0,023/0,021 trên holdout 08 và 4,391/4,330 trên adverse holdout 03. NewSP development 2 có 15/15 lần hoàn thành cho C3/C6 và 15/15 timeout cho B0/C1. Mẫu này thiếu bộ nghiệm B0 hoàn chỉnh để kiểm tra completeness và tính speedup. H3 không qua screening vào confirmation. RF67-R1 tái tính cùng quyết định sau khi kiểm tra chặt hơn receipt, native context và resource outcome.

C1 giữ phạm vi qualification RF65/R1 và đáp ứng quy tắc giữ cấu hình tham chiếu của RF67. C3/C6 vẫn hữu ích cho workload cụ thể. Các mẫu synthetic và NewSP chưa đại diện cho dữ liệu IF-2 đích. Phép đo ngắn chịu độ phân giải launcher. Không có chứng nhận tối ưu phổ quát hay novelty.

## Ba identity

| Vai trò | Identity |
|---|---|
| Integration RF69 | `11dc92c7b44d229167567908b8b784e5d41cd93a` / tree `20d7e91ddda50413ef2b28c23be6be93e16742da` |
| Build source của RF65 Release | `141b9e3d3b55db20b95070a88e543d3cb260baa4` / tree `8194355b29d463c50a2d3b35d6d399122bbec701` |
| Research candidate | Review head `d5d8f3fafe4bea4c9788bd9bf9c7e8d0f4b8bede`. Binary build từ integration RF67 cộng sealed production patch. |

[Manifest](e2_freeze_manifest.json) · [Index nghiên cứu](e2_research_evidence_index.md) · [Quyết định RF67](../optimization/e2_configuration_selection_decision.md) · [Closure RF67-R1](../optimization/e2_deep_evaluation_r1_closure.md)
