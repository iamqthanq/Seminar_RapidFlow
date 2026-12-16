# Index bằng chứng nghiên cứu E2

Các thư mục dưới đây là đường dẫn tương đối từ Desktop của máy xác minh. Mỗi digest trong bảng là SHA-256 của `SHA256SUMS`. Kiểm tra từ thư mục tương ứng bằng `sha256sum --quiet -c SHA256SUMS`. Các bản gốc giữ nguyên và gói chạy không mang raw archive của các campaign.

| Giai đoạn | Tài liệu và quyết định |
|---|---|
| Bare M2 frozen | [Contract V2](../bare_m2_v2_freeze_contract.md). V1 source `08062cb51351bf2af4e5235cea255015ab7fe2e4`. V2 source `4b3f09545b8475b74c1ea145fa85c05313a1e36c`, tree `441c76110a2f2ecc7b5ea47f08428146d82fb969`, binary `af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223`. |
| RTT-01 | [Orbit validation](../optimization/rtt01_validation_report.md) |
| RTT-02 | [DM-B validation](../optimization/rtt02_dm_b_validation.md) |
| RTT-03 | [Static native validation](../optimization/rtt03b_native_static_frontier.md) |
| RTT-04 | [ORDER-C native validation](../optimization/rtt04b_native_order_c.md) |
| RTT-05 | [FCM R1 closure](../optimization/rtt05b_r1_evidence_closure.md) · [Review](https://github.com/iamqthanq/Seminar_RapidFlow/pull/61#pullrequestreview-6156506085) |
| IF-3 | [Contract](../if3/IF3_CONTRACT.md) · [Validation](../if3/IF3_VALIDATION_REPORT.md) |
| RF63 | [Consolidation report](../optimization/e2_consolidation_report.md) · [Review](https://github.com/iamqthanq/Seminar_RapidFlow/pull/64#pullrequestreview-6162742592) |
| RF65/R1 | [Qualification](../optimization/e2_final_qualification_report.md) · [Review](https://github.com/iamqthanq/Seminar_RapidFlow/pull/66#pullrequestreview-6165314312) |
| RF67/R1 | [Deep evaluation](../optimization/e2_deep_evaluation_report.md) · [R1 closure](../optimization/e2_deep_evaluation_r1_closure.md) · [Accepted review](https://github.com/iamqthanq/Seminar_RapidFlow/pull/68#pullrequestreview-6172617890) |

RF63 raw evidence có `consolidated/attempts.jsonl` và các provenance pointers. RF65 có `full/`, `focused/`, `if4/` và `if5/`. RF67 giữ raw báo cáo theo phase, `condition` trong attempt receipt và các bản biểu diễn dẫn xuất trong `exports/`, gồm `attempt_metrics.csv`, `step_metrics.csv`, `paired_comparisons.csv`, `interaction_analysis.csv` và 18 hình dưới `exports/figures/`. RF67-R1 giữ strict re-audit và `minimal-final/reconciliation.json`. Các workstream dùng chung một số evidence, vì vậy số lượng các phase không cộng thành số lượt độc lập.

| Archive | Manifest SHA-256 |
|---|---|
| `RapidFlow_RF46_Evidence_20261201_001423_0Cbf` | `ba7e1ef07ff6cb7d6b17ad94aad144aa214785441f30a829f35efe46068ac041` |
| `RapidFlow_RF50_Evidence_20261201_134105_M0qs` | `639c39c5e875f7212ac301dbe8284cc178e197ebb58c1df5f40e2851abe5d2af` |
| `RapidFlow_RF50_R1_1_Evidence_20261201_170044_aDVz` | `db41e4d74cdfe513ffa012946f67e308f033db0361c624df647aadccf336e673` |
| `RapidFlow_RF50_R1_Evidence_20261201_155400_omSt` | `a6659f8a8fe6ce04ccdb4ac60e1127c1a60060d8f163a78506072bbc1dc56c4e` |
| `RapidFlow_RF52_R1_Evidence_20261201_213842_TO7qlI` | `0f2a8db81d6fd96197f531fb2653e69c093457a167ba50c41a6960820fe2cf64` |
| `RapidFlow_RF52_RTT02B_Evidence_20261201_185354_taST` | `fb03ba325f195ef5b879ec7de579a8ab306c47c5715763e9608d29250d62c26b` |
| `RapidFlow_RF54_IF3_Evidence_20261202_082709_Wydvkp` | `ce952b3ff5cc99234764d828ab70836e44f9233185b79c880b851528605f1524` |
| `RapidFlow_RF54_R1_1_Evidence_20261202_134453_za1pT9` | `b364ad72ba7bd64b8f6188824303e772c5d8ac5be872f5dd51d3c1ce913f79a2` |
| `RapidFlow_RF54_R1_Evidence_20261202_093931_57e0Oe` | `b719f0e23cb04cdedbdac29f86d95bcd6a5c7b971ec29dea20f2fb1efdc99bc9` |
| `RapidFlow_RF56_RTT03A_Evidence_20261202_145415_xqMxH9` | `ffcfa58c96a3126a5f94fc22a98ef9973b3aa50dfbad7e6e5b82936891741db8` |
| `RapidFlow_RF56_RTT03B_Evidence_20261202_151903_D02Vt2` | `a7383b453551412a3682cec7c400d9794a28cb80117370ecad5941421f4ff5a2` |
| `RapidFlow_RF56_RTT03B_Evidence_20261202_151903_D02Vt2_Push_Receipt` | `6383a8c0fbcf2b545c6fc9b9ca3918d14c0a8575551b1bc55f9ddacf7a5c0130` |
| `RapidFlow_RF58_RTT04A_Evidence_20261202_190543_TONbu2` | `0de5d48f7b9dada8aaef9fb0d1f8e760833c723ba16b06ebe1739a0bfe2d83a0` |
| `RapidFlow_RF58_RTT04A_Evidence_20261202_190543_TONbu2_Push_Receipt` | `36bd888bf3e705e13bd0f918e07f0d9d9109e307e4ae21672f41add6a6a023f6` |
| `RapidFlow_RF58_RTT04B_Evidence_20261202_201717_UpNXJt` | `129feb7b3051423a3bbc2b397ed8f62aff002a308f389a4ebbf03624c63f9ebd` |
| `RapidFlow_RF58_RTT04B_Evidence_20261202_201717_UpNXJt_Push_Receipt` | `d63745f8f83fb087cf6c12a70e7aba10a26afb5a63de8738acf852fd6fd6def2` |
| `RapidFlow_RF60_RTT05A_Evidence_20261202_214311_YgViz4` | `c02025c7bf9d8519c5268653dd5d6546bc1d690e879a324d05f502e059d6464e` |
| `RapidFlow_RF60_RTT05B_Evidence_20261203_000623_Jlur4H` | `b177aa0635e62239a161c1300b844201d6fe202b69fd26202754f3d4fef2128f` |
| `RapidFlow_RF60_RTT05B_Evidence_20261203_001543_r2wMuK` | `b60b84304c33626179edd644b5531930146fb309419d2359712e5951c06d03fa` |
| `RapidFlow_RF60_RTT05B_R1_Evidence_20261203_005154_INlpDB` | `14c9da2e7c5e5f9528c7c767e4a63258fe83e9fb1a459c68702878db82c56e6b` |
| `RapidFlow_RF63_E2_Consolidation_Evidence_20261203_085029_zjSklD` | `a8ea759af95a81bd21abf4984290086b35188697ae578dabfc296c83f3f17870` |
| `RapidFlow_RF63_R1_Evidence_20261203_092520_o0oINl` | `2635ffae0d8ad5968011d5f9a7aa9083b44caca83a8f8d68d4e7d861c1e6a298` |
| `RapidFlow_RF65_E2_Final_Qualification_Evidence_20261203_095837_nHlSTw` | `660260682a00e0f77c80735ef850b025c5a264d06346f11eddb393fe1a00676c` |
| `RapidFlow_RF65_R1_Evidence_20261203_141033_1kAd7N` | `1bbc0b0f6261f0956c805e052a84aa2625cc5dcb303c15200f21cc5421682166` |
| `RapidFlow_RF67_E2_Deep_Evaluation_Evidence_20261203_163347_lK3LVy` | `ced71df57f9c240f585038f426dfd291392effd1fb837e588eb76b4fb369d8f8` |
| `RapidFlow_RF67_R1_Evidence_20261203_214235_TvflIc` | `64020abd85548163193b31a7a848618f05f03bea7233a7dfd70118c3f3c18c10` |
| `RF65_Independent_Review_NmesVH` | `31da5ad03a23a02a4dbe26f23c7a034a345535baa34473534999cc2e12c9fcb0` |
| `RF65_R1_Independent_Review_kokASB` | `53b647526e9a06c765f957113b2d1ca504fdc4eb4d57ab98a6233766a3b35114` |
| `RF67_Independent_Review_YCfRVC` | `1f6ef53be607711597f817d5dc773eb312062d4ae6691790465bac35d9c721e8` |
| `RF67_R1_Independent_Review_EOoiLI` | `bce9c80caa0ff4e22902803bb67c67384e32f2c088c211266751b452dbdf9539` |
