# solidworks-com

L0 · 0.1.0 · experimental · Windows PowerShell COM · `src/pcba_workbench/adapters/solidworks_com.py`

- `export_step_to_sldasm` 接收 STEP、目标 SLDASM、可选安装路径、超时秒数和 subprocess.run 兼容 runner。默认 180 秒。需要本机可用的 SolidWorks COM 注册、许可与脚本执行权限。
- 优先附着已有实例，避免保存已打开的文档。使用 LoadFile4 和 IModelDocExtension.SaveAs3，先保存零件与子装配，再保存根装配并检查引用路径。退出时关闭导入文档，已有实例恢复原活动文档。不会按进程名终止程序。
- 缺少工具、导入为单零件、引用不可访问、超时、缺少关联件或 OLE2 签名错误均报 ToolError。返回文件路径、装配体字节数、容器检查状态和耗时。
- `tests/test_wave7_pro_features.py` 使用 mock 验证契约。尚未验证真实 SolidWorks 版本、保存后重新定位引用和装配体打开结果。
