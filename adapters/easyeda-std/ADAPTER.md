# easyeda-std

L0 · 0.1.0 · experimental · 本地文件 · `src/pcba_workbench/adapters/easyeda_std.py`。

- parse_easyeda_std 接收 PCB JSON 或标准版交换目录、ZIP，以及可选表头映射和缺省板厚。输出 DesignSnapshot，来源 easyeda_std、修订类型 easyeda_std_export。
- 解析 10 层直线矩形 TRACK、HOLE、PAD 圆孔、LIB 属性与子图元。交换包调用 exchange-package。原点、单位、孔和旋转约定见 ADR-0006。
- 无法确定板面、位号重复、槽孔或不支持的板框报 InputError。默认板厚 1.6 mm 仅在源文件缺失板厚时使用并告警。每次均注明本机标准版客户端未实测。
- 验收见 `tests/test_wave2_models_inputs.py` 的标准版 JSON、目录和 ZIP 用例。
