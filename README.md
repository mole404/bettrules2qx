# bettrules2qx

把 [appshubcc/bett-rules](https://github.com/appshubcc/bett-rules) 的分流规则集转换成 **Quantumult X** 可以直接引用的 `.list` 文件，每天自动更新。

生成源是该仓库 `meta` 分支下**带类型**的产物（`geo/geosite/classical/` 与 `geo/geoip/`），不是已经扁平化的 `.list`，所以 `DOMAIN` / `DOMAIN-SUFFIX` / `DOMAIN-KEYWORD` 的区分是完整的。

## 目录结构

```
rule/QuantumultX/<分类>/<分类>.list   生成产物，每天覆盖
supplement/<分类>.list                手工维护的补充规则，生成时合并进去
config/categories.json                分类 → 上游规则集的映射
generate.py                           生成脚本（仅用标准库）
SUMMARY.md                            各分类条数，每次生成时更新
```

每个产物文件头部是分类名、作者、条数统计和最后一次内容变更时间，正文一行一条，格式为 `类型,值,分类名`，与主流 Quantumult X 规则集仓库一致。

## 在 Quantumult X 里使用

把原来的 `[filter_remote]` 条目换成对应分类的地址即可，其余字段沿用：

```
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Direct/Direct.list, tag=Direct, force-policy=direct, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Apple/Apple.list, tag=Apple, force-policy=direct, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/iCloud/iCloud.list, tag=iCloud, force-policy=direct, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/WeChat/WeChat.list, tag=WeChat, force-policy=direct, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Oracle/Oracle.list, tag=Oracle, force-policy=direct, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Google/Google.list, tag=Google, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Microsoft/Microsoft.list, tag=Microsoft, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/AI/AI.list, tag=AI, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Twitter/Twitter.list, tag=Twitter, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Telegram/Telegram.list, tag=Telegram, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/GitHub/GitHub.list, tag=GitHub, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Steam/Steam.list, tag=Steam, force-policy=代理, update-interval=86400, enabled=true
https://raw.githubusercontent.com/mole404/bettrules2qx/main/rule/QuantumultX/Proxy/Proxy.list, tag=Proxy, force-policy=代理, update-interval=86400, enabled=true
```

文件里每行第三列写的是分类名，带上 `force-policy` 之后会被忽略，所以不需要建同名策略组。`update-interval` 建议设成 `86400`，与上游每天更新的节奏一致。

> **顺序很重要：`Proxy` 必须放在所有其它条目之后。** 它来自上游的 `geolocation-!cn`（全部非中国大陆域名），里面包含 **841 个单标签后缀**（`ac`、`tw`、`uk`、`abbott` 这类 TLD / 品牌后缀）。这类规则会命中该后缀下的所有子域，放到前面会把本该直连或走专用策略的站点一起吃掉。Quantumult X 默认开启「分流匹配优化」，同一类型内按列表顺序优先匹配，所以把更具体的分类排在 `Proxy` 之前即可。

## 分类与来源

| 分类 | 上游规则集 |
|---|---|
| Direct | `geolocation-cn` + 补充：例外直连域名 |
| iCloud | `icloud` + 补充 |
| Apple | `apple` + 补充，另含 `geoip/apple` 的 IP 段 |
| WeChat | `tencent` + 补充 |
| Oracle | `oracle` + 补充 |
| AI | `category-ai-!cn` |
| Google | `google` + 补充，另含 `geoip/google` 的 IP 段 |
| Microsoft | `microsoft` + 补充 |
| Twitter | `twitter` + 补充，另含 `geoip/twitter` 的 IP 段 |
| Telegram | `telegram` + 补充，另含 `geoip/telegram` 的 IP 段 |
| GitHub | `github` + 补充 |
| Steam | `steam` + 补充，另含 `geoip/steam` 的 IP 段 |
| Proxy | `geolocation-!cn` + 补充 |

## 已知差异

- **主机正则无法转换**：上游 `DOMAIN-REGEX` 在 Quantumult X 里没有对应规则类型，会被丢弃并计入生成日志。当前丢弃数量：`Proxy` 151 条、`Direct` 3 条、`Google` 2 条、`AI` 1 条，其余分类为 0。
- **IP 规则会触发 DNS**：Quantumult X 没有 `no-resolve` 参数，IP 类规则遇到域名请求时会先做一次本地 DNS 查询。这是客户端限制，不是转换问题。
- **条数比原上游的同类规则集多**：`geolocation-!cn`、`geolocation-cn` 是覆盖面很广的集合，换成它们会让个别文件明显变大——`Proxy` 36,169 条、`Direct` 5,711 条，而按服务名整理的分类通常在几十到两千条之间。规则匹配是按类型和顺序走的，条数本身不是主要开销，但如果你只想覆盖特定站点，可以只引用需要的分类。
- **`supplement/` 的作用**：上游没有、但本地需要保留的规则写在这里，例如支付、登录、私有 CDN 这类域名。生成时按「类型 + 值」合并并自动去重；如果某条规则后来被上游收录，它会自动被识别为重复而只保留一条。

## 更新方式

`.github/workflows/update.yml` 每天北京时间 17:30 运行一次，也可以手动触发。只有产物内容真的变了才会提交，规则没变化的日子不留空提交。`UPDATED` 记录的是该文件内容最后一次变化的时间（UTC+8），不是本次运行时间。

生成过程带校验：上游出现未知的规则类型、任一分类产出为空、或某个分类的规则数相比上次下降超过 30%，构建直接失败并且不提交，仓库保持上一次的完整规则集。

## 许可

本仓库的规则数据来自 [appshubcc/bett-rules](https://github.com/appshubcc/bett-rules)（GPL-3.0），转换产物同样以 **GPL-3.0** 发布，见 [LICENSE](LICENSE)。
