# 情景与因子

以下演示比较相同食用重量的两项情景。

```json
{"items":[{"name":"猪肉","quantity":200,"unit":"g"}],"alternatives":[{"name":"鸡肉","quantity":200,"unit":"g"}]}
```

用 g 或 kg 输入食用重量。中国食物的谷物、薯类、豆类、蔬菜、水果、畜肉、禽肉、奶类、蛋类、水产品采用 [CFLCAD](https://doi.org/10.17632/37jnjbt454.4) 的[食品组均值表](https://doi.org/10.3389/fsufs.2025.1502264)。同属畜肉组时，不能据此区分牛肉和猪肉的具体足迹。

商品示例为 `iPhone 16 128GB`，单位为台。仅支持 [Apple 2026 报告第 78 页](https://www.apple.com/environment/pdf/Apple_Environmental_Progress_Report_2026.pdf#page=78) 中 16、16 Plus 的 128GB、256GB、512GB 六种配置，含使用和报废。勿与同一设备全寿命用电重复计入。

其他商品可用件、台或 kg，逐项提供 `factor_kgco2e`（每件、台或每 kg 的 kg CO₂e）、`source` 与 `boundary`。仅使用用户给出的可追溯数据。
