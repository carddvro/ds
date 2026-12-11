# Версия 1 модели NPL — состав

Зафиксирована: 2026-11-30 08:48:24, запуск `20261130_084824_44dbf0`.

## Таблицы project

| таблица | строк |
|---|---|
| `project.project.pd_forecast_model_v1` | 20 |
| `project.project.pd_backtest_model_v1` | 50 |
| `project.project.pd_train_model_v1` | 131 989 |

Данные по кредитам лежат только в `pd_train_model_v1` (project); в этой папке — код и агрегаты.

## Файлы (SHA-256)

| файл | sha256 |
|---|---|
| `code/model/common_model.py` | `62b02abfb76124b23a50c121e7889f83c62dce56b369fdca16450d71e06f28d5` |
| `code/model/m00_env.py` | `2feb88d7ffd9d5a3ce63a4db037bf2e40d55e3c928df1e9260688dfc171e0956` |
| `code/model/m01_cohort_base.py` | `1e2b378e0cc6a7c5ed108cf8cde17e65cca616c9fba809e72651faccd395ab9a` |
| `code/model/m02_univariate.py` | `c8a7833d4a87a22a135cb3f0f8aa7a8f1de36d6308656c6734ca69a39af72674` |
| `code/model/m03_backtest.py` | `27a7de0939ac6e8feb937ccbd2853c7979d7d31dfad4983166f637fae9bb24b7` |
| `code/model/m04_choose.py` | `7ef0b5bf461ac1b68c244034e980d46b5e25d8cb8263d8845dbdcbe659cf7fb1` |
| `code/model/m05_holdout.py` | `6bc5b9293af8bbfb4248fc7372a7658e2b608ca5473d99d9bf092af2f32fccfe` |
| `code/model/m06_final_fit.py` | `e993150c0d7cc75105c427a2432ee2fd38ce3be2e291e01bc99721b7b04c3da9` |
| `code/model/m07_forecast.py` | `80c4bd32d865bcbbd83fcdcb6554e97d4279abd7429c1388b9edc612f3fb9ff5` |
| `code/model/m08_charts.py` | `248f51d53487782b2fffcc2e4c36b3276b968ef05f1d5777948308efaff5f6c5` |
| `code/model/m09_summary.py` | `f48a6629b565d56347ebe54198241ce61983b3f4736e22d705bdbe2d0b25f152` |
| `code/model/m10_region33.py` | `053cbb87aa7e5a6b8ed754d1a2962144ab68409194ab50b9322b5d09deb4a863` |
| `code/model/m11_consumer_2026_07.py` | `7091c37c60210fbdaee2de7440836c5951bb8fa7b2f13a6e680181124072f045` |
| `code/model/m12_consumer_shift_window.py` | `867ef7167ea1a0ffddad9d19e22df72f759ecb5a093156df41a5a78d97b45882` |
| `code/model/m13_consumer_cure.py` | `71136a449481f2c254863919c3ad2272e941910536a95fa4d2171d04239b902b` |
| `code/model/p00_backup.py` | `80ea6b103e7a5eab357a89c087099e8a326d2ff88f830c548b03bd3b96081103` |
| `code/model/p01_mortgage.py` | `7fe8e6872ef3e84b291801681a78d46ac466df828c3b4d89279b3fc00b917685` |
| `code/model/p02_shock_c.py` | `8457586c1cd472ae40ccd500a7d182ee6a7672c9c84e665b7860a2bc5820b29e` |
| `code/model/p03_forecast.py` | `b0050ca8a0c9426e3d6add779b2303491d6108be6e6923f75bba4f47b2445938` |
| `code/model/p04_summary.py` | `fa95216e1e5dab8e441b2f2274475f42e78246e1a0c39835c270e8de8aed7add` |
| `code/model/r04_ipo_univariate.py` | `494a8d479d34cdebb83203aa846becc03e5209cc88e873e7fb9be5f2f6028e6d` |
| `code/model/r05_ipo_backtest.py` | `61093da3473816e005350cd5de537e20b098d1f6684fbe06734a3b8160e28ea8` |
| `code/model/r06_ipo_forecast.py` | `18735d3fe45d92dbe70884558295cfb004ce5a1f9545eabe3508b7a9e992565d` |
| `code/model/r07_ipo_summary.py` | `a9b2a71fff70524280000d8405b39fbdd02a51e2825750d8ed906a16671e177f` |
| `code/model/v01_freeze.py` | `2325d051b57ed09b6170bd2f7497874c22402e23a15814c51b22a075335c763c` |
| `code/steps/r00_ipo_missing.py` | `d093bacafd36453fb2778331e8bca294f3be5c70187b7e71c6ed3f9d461eefa0` |
| `code/steps/r01_ipo_daily.py` | `2c2f25d7444a167c9718e2104d40c11d027d109afd57f0e3d284ec1d7ccbeb12` |
| `code/steps/r02_ipo_features.py` | `e216c18054d0717e02ca89fe05bb92c36b2d7c0039f5f6fa463c831aefc34640` |
| `code/steps/r03_ipo_checks.py` | `a035fd3e94aec8bff917fa585afdd4bb23e09873c049502d4ee72f141bd95444` |
| `code/steps/s00_env_check.py` | `ef6d2dbc18419620026cce1187a5b66c6d26bc71c81ce3f747a1816e1ab789f2` |
| `code/steps/s01_structure.py` | `37dc21bd45265a6e2883396552ba97db848e164d25c6953dc211f46d90ac69e2` |
| `code/steps/s02_snap_calendar.py` | `b6d6ae51ed73ecbd3a32808e1c9805a3eb546aebfc88dbd257427898bce81082` |
| `code/steps/s02b_daily_coverage.py` | `5e040e9a7c9fe83a97f42598a3f438c2df41c24fed7bbf08fc3c0f692296ebb5` |
| `code/steps/s03_snapshot_keys.py` | `10ea3ccc6a6c15ed65a0640991b27c42242631e5cf6678848ab481749668a339` |
| `code/steps/s04_t1_speed.py` | `028e5ac8cd0ef691dfda85ed3b55300ab98de65585841378eb8e61a16f087b6d` |
| `code/steps/s04b_t1_fast_speed.py` | `591855826a07ff93e745d548ac13b3dc2bbb99b72a2ff93245ad503364a4180a` |
| `code/steps/s04c_t1_fast_check.py` | `953f46281599f6f4420fc434ef413d00e9b2b4a32377c778625c28af95e85707` |
| `code/steps/s05_t1_build.py` | `a698449428ac74cea224cdac0a78a763fe90ecdc50a35609ac8538ea18840f92` |
| `code/steps/s05b_t1_fast_build.py` | `39da81f589a956c16440c637925bab4a01dd07106bacaf7878764dae0ca31f11` |
| `code/steps/s05c_check_t1_merge.py` | `9b51a1a52ba3c01937c80bd9d959b1b6a1e56add2a6eeb8019cc76468a7394a2` |
| `code/steps/s05d_drop_t1_summary_part.py` | `b8e2174cda32eb555e431c9dd3e498e46ea76157e97a994012ba6d6889a4839a` |
| `code/steps/s05e_drop_t1_episodes_part.py` | `d7bd27eaedcfdfca603f3cc74dfd742ca6d685e973bf093d66b26d021a0a5779` |
| `code/steps/s05f_drop_fast_check.py` | `f87e67fa8651dd1c4a3cafb924cd7790f65fff4b8a9a9451d42c3afd206c9779` |
| `code/steps/s05g_drop_events_part_2025_03.py` | `8eec346cb90fb34650617125e071df465c5009dd47e0617fa4797de6e148ed80` |
| `code/steps/s06_t2_build.py` | `72586bd6ae1a26ef015574cb50a8b53cacbba3b24fc856b5227f46d755509016` |
| `code/steps/s06b_t2_explain.py` | `a54048b20c1f647c2498caf525e79d4ab15f2afc6a82f0d054b10dff9bf55975` |
| `code/steps/s06c_t2_probe.py` | `5eaeec9101016bbd895690c0ab294ecc2fddff593f442bdb18433b4f5b6fa50e` |
| `code/steps/s06d_t2_daily_build.py` | `41d52d89e23e2da53e9cbed04eb5c31c072a3dcf105e88aef4e6c4a33f2ac639` |
| `code/steps/s06e_t2_agg_probe.py` | `251e212068f3e5fc71cb7038b223af5a065aa040d6166344c5b7f8e67423e75d` |
| `code/steps/s07_t3_train.py` | `7d9cca11e59f1ca95f4c04a4821875d730612ebdc35b64db92f3016b43ab00a5` |
| `code/steps/s07b_cohort_2024_impact.py` | `9863e33f4055091c3d5377d4bc4ff6a6a7e3ec9a0c6cb12cce34a411a5dd868b` |
| `code/steps/s07c_check_t2_stage.py` | `a7f7ecfa211815bc0d8adafba4ebaa6c02df1c22a6ed77b395bf97c6d291f529` |
| `code/steps/s07d_drop_t2_stage.py` | `cd204989352c56b0a8c08325a41adee5b28aeac1bb8a9f5885a6b76e3ee74439` |
| `code/steps/s08_v21_stability.py` | `4cf6fe5faaeeb2e6ea053296b59033de271f4f8ab0032c916fa8c5fad3f403a7` |
| `code/steps/s09_v22_holes.py` | `2e0546b8fd7169d949c90ceb56d7e25794c6b0cf70d3297ad7ba5cfada8660e8` |
| `code/steps/s10_v23_features_found.py` | `f129f902702fcac280956a77d604554db8c069c85fdf50a01facb000a510f4f3` |
| `code/steps/s11_v24_empty_features.py` | `90363c7fff873cfa5c07dfe99e1e3e60873cd8511509b19040730d5b76ea6594` |
| `code/steps/s12_v25_cohort_analysis.py` | `df74465aeb51262826909b43db809bdc76d2d88104c1bed1fb01488b28eacc50` |
| `code/steps/s12b_mortgage_gap.py` | `0c6a3bae9223be42a15659078b44d8a9161a09ad90f47f1345213ec4ed9e337b` |
| `code/steps/s13_v26_exit_overdue.py` | `6939f5cc43a77389809c96dfe43fbb7277c432417e142f78ca4fea695b33dad2` |
| `code/steps/s14_v27_volumes.py` | `9aa882b67c184ec6f434f75ad57db9b0a1ccb5df1a939969016fce4769aac4f0` |
| `code/steps/s15_v28_client_history.py` | `9659850c13ba0e59fe44070d7e3206817d2124cd5d237f725ac5ccd05309b333` |
| `code/steps/s16_v29_issue_day.py` | `227b8657ea0290ac501c153f3f50af596b4d1572ab577af97cfdb5814d49f950` |
| `code/steps/s17_vintages.py` | `d604d04b70e7a1a6859fe589d48d26514e31e2740c35b0b5a5d5a71a1c3457e2` |
| `code/sql/queries.py` | `0ab64df787787f500fd50f5265dff618a479d042a9f8f45ffe7f02b2c92fb50f` |
| `code/sql/queries_fast.py` | `01607e2db6a395bddd65e209e1906a20d68215ca6ca5b1847e071384a0a0e846` |
| `code/config.py` | `c8626dc55530c6eedd20bce9a2a0caaebbf91a153c9f526c13629519ec25145f` |
| `code/common.py` | `9a81222d564bd56ca042f395613e08a74ad24457538f30090f82e3f7fc1d567d` |
| `code/run_cleanup.sh` | `59c18865b070f55267c62e14f2fdc5606f6ac90e319c0c91f3f813e260fea10e` |
| `code/run_day.sh` | `8dc4ce6163a92698b8477941386c7bea0cf09f1adef4d30d8a0b061ac394b81d` |
| `code/run_final.sh` | `76e27b9eb67b299ecd24afa7be5ad2d01f37e93f50d8c86e7d25eb6c42ff108e` |
| `code/run_night.sh` | `345d39f3ec710f5dfc620528f06be76cf5005f0d2384ee6e048bfe5c1a76e478` |
| `code/run_night2.sh` | `178b020d0a7f8c1608ee270d1a694334f75675c13623f8d84cbccf26629c0b80` |
| `code/run_p4.sh` | `2755ee90e40c9a36d10ba178e666d07ab0efa3d745783e568f5d2f135f22ee79` |
| `results/m01_cohort_base_cohorts_20261129_154317.csv` | `94deecd43b02a7dfd6051c9f588f46747ce9bbdf3be831a9a8cd4a962ccf8c3d` |
| `results/m04_choose_metrics_20261129_154517.csv` | `1b0f6f57b2bb31ef78aaf4317b70b31f5c40676feec8837f6be482dbb6873033` |
| `results/m05_holdout_metrics_20261129_154553.csv` | `573c7285d7b3c3af3bd408110577af29e213d555380d61036d652ce04a2a0f21` |
| `results/m06_final_fit_final_20261129_154643.json` | `c7483cb68fade7a4dcea719ce1c6b8f9c6285892721f66c7fefaaf0b73e62cf1` |
| `results/m06_final_fit_coefficients_20261129_154643.csv` | `686e3e291a9786ab0acae389387299a312112c6cf2397c0feb55df78ed7fa7b9` |
| `results/p01_mortgage_choice_20261129_174907.json` | `28fcfd0f54187d0434f21917febb8d14ed9e8138d04bd0cedaba1010357902ab` |
| `results/p01_mortgage_metrics_20261129_174907.csv` | `ac3cc0014e806a00eef813d45359cf7c29edc6e702d90ed7df93dff076ed26f5` |
| `results/p02_shock_c_choice_20261129_174944.json` | `e4e1a9de6027022a6712cef3dcdc6c284723ed9ae9b1952b3127c4ea64ae7e64` |
| `results/p02_shock_c_coverage_20261129_174944.csv` | `6691666e05b7447c7bb62abee04bb408688da5d1cf319d58098194e72953cb51` |
| `results/r05_ipo_backtest_choice_20261129_233006.json` | `5f89170576d1ad4901383971edb010fe4670069afa07112a6b1aa3756c7ef27e` |
| `results/r05_ipo_backtest_metrics_20261129_233006.csv` | `18fdc02f0e03191b6c27e509f0fddb9458a50a59567d43cdf731018b0fd1ebff` |
| `results/r06_ipo_forecast_final_20261129_233012.json` | `614c3fffe8c183d33ef450ec6f993c9e68fd17dffdf2f6c8ffde1e7261173651` |
| `results/r06_ipo_forecast_coefficients_20261129_233010.csv` | `17b79f99d819acb3a251df8562036a284bfb9c81c2ec749959db96af3d9cfce7` |
