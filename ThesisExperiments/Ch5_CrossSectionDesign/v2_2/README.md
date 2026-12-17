# v2.2 原图断面、轨道与安装基准接入

原厂真实验证不再调用`get_oem_panlong_reference_bridge()`的简化断面。新适配器保留原图2EC6AC全部19,014条矢量线段、实际28b轨道轮廓及安装参考，已有v2/v2.1不覆盖。

```python
from v2_2.original_geometry import load_original_bundle, build_cases, verify_case
bundle = load_original_bundle()  # 验证原DWG/DXF和122个紧凑车文件哈希
positive, negative = build_cases(bundle)
result = verify_case(bundle['bridge'], negative)
```

```powershell
E:\python3.12.0\python.exe -X utf8 -m unittest discover -s v2_2 -p test_original_geometry.py -v
E:\python3.12.0\python.exe -X utf8 v2_2\run_original_drawing_checks.py --output <新目录>
E:\python3.12.0\python.exe -X utf8 v2_2\plot_original_drawing_checks.py --input <上述目录>
```

仅车体作刚性平移，共原桥中线并对齐活动侧推算吊孔参考；不缩放桥梁、不移动轨道、不倾斜车体抵消20mm差。未知安装点返回`INPUT_INCOMPLETE`；正例返回原图关系复现和待确认状态；负例拒判严格限于当前接口对应及无额外偏置转接条件。

几何验证范围为已识别的腹板/底板/顶板条带与凸直端塔柱投影。全桥所有材料拓扑尚未辨识完成；空腔/附加边界不擅自填实。不同纵桥向柱的横断面投影可能重合，保留原始构件对并另报唯一投影区域数。不能把二维投影判为完成三维实体干涉、运动扫掠、人员通行或整车安全验收。

`1mm`只用于原图坐标一致性提示；它不是制造安装公差。名义4200、实际轮廓中心距、吊孔参考间距与尺寸界线投影分别保存。旧34任务仍属旧断面实验，不能据此自动更新其通过结论。桌面入口及在线求解器未在这一步改写。
