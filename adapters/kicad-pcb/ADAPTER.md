# kicad-pcb

L0 · 0.1.0 · experimental · 本地文件 · `src/pcba_workbench/adapters/kicad_pcb.py`

- `parse_kicad_pcb(path, default_thickness_mm=1.6)` 离线读取 KiCad 6–8 的 S 表达式，输出 `DesignSnapshot`。板厚缺失时回退并告警。预览调用 `preview_kicad_pcb`。
- 支持 Edge.Cuts 的轴对齐矩形和四个等半径相切圆角。独立安装圆孔先按封装角度变换再居中翻转 Y。底面角度适配装配层的 Rx(180) × Rz。身份依次使用 uuid、tstamp、位号。
- 不闭合、非矩形、封装内切口、安装槽孔、位号或 ID 冲突均报 InputError。解析耗时与告警随工作台项目记录。
- 合成样例见 `tests/test_wave7_pro_features.py`。真实客户端导出与底面样板仍须核对。
