# 实验结果目录

本目录存放 `observer/dom_probe.py` 的**真实运行输出**与后续 A/B 对照实验结果。

生成方式（Windows / Python 3.10+ / 已装 Edge）：

```bash
pip install -r requirements.txt
python observer/dom_probe.py --output results/probe_sample.json
```

文件命名建议：
- `probe_sample.json`：内置离线测试页的 DOM 语义采集输出；
- `probe_example.json`：指定公开网页的输出；
- `ab_compare.md`：后续「纯截图视觉」vs「结构化 + 局部视觉」的对比表与结论。

> 注意：本目录只提交实际跑出来的结果，不提交手工编造的样例数据。
