# bettrules2qx

把 [appshubcc/bett-rules](https://github.com/appshubcc/bett-rules) 的分流规则集转换成 **Quantumult X** 可以直接引用的 `.list` 文件，每天自动更新。

生成源是该仓库 `meta` 分支下**带类型**的产物（`geo/geosite/classical/` 与 `geo/geoip/`），不是已经扁平化的 `.list`，所以 `DOMAIN` / `DOMAIN-SUFFIX` / `DOMAIN-KEYWORD` 的区分是完整的。

## 目录结构

```
rules/<分类>.list          生成产物，每天覆盖
supplement/<分类>.list     手工维护的补充规则，生成时合并进去
config/categories.json     分类 → 上游规则集的映射
generate.py                生成脚本（仅用标准库）
SUMMARY.md                 各分类条数，每次生成时更新
```

每个产物文件头部是分类名、作者、条数统计和最后一次内容变更时间，正文一行一条，格式为 `类型,值,分类名`，与主流 Quantumult X 规则集仓库一致。

## 分类与来源

| 分类 | 上游规则集 |
|---|---|
| Direct | `geolocation-cn` + 补充：例外直连域名 |
| iCloud | `icloud` + 补充 |
| Apple | `apple` + 补充，另含 `geoip/apple` 的 IP 段 |
| Oracle | `oracle` + 补充 |
| AI | `category-ai-!cn` |
| Google | `google` + 补充，另含 `geoip/google` 的 IP 段 |
| Microsoft | `microsoft` + 补充 |
| Twitter | `twitter` + 补充，另含 `geoip/twitter` 的 IP 段 |
| Telegram | `telegram` + 补充，另含 `geoip/telegram` 的 IP 段 |
| GitHub | `github` + 补充 |
| Steam | `steam` + 补充，另含 `geoip/steam` 的 IP 段 |
| Bilibili | `bilibili` + `geoip/bilibili`，B 站域名 53 条与 IP 段 2 条 |
| GlobalMedia | 第三方列表 [LM-Firefly/Rules](https://github.com/LM-Firefly/Rules) 的 `GlobalMedia.list`，域名与 IP 一起转换 |
| Proxy | `geolocation-!cn` + 补充（不含 IP 规则，IP 直连一律交给 `cn_ip`） |
| cn_ip | `geo/geoip/cn.list`，中国大陆 IP 段（纯 CIDR，6269 条 IPv4 + 3422 条 IPv6），用来替代 QX 原生 `geoip, cn` 本地规则 |
| Private | `private`，路由器与内网设备管理页域名（纯域名，132 条） |

## 已知差异

- **部分类型无法转换**：`DOMAIN-REGEX`（上游 geosite）和 `PROCESS-NAME`（第三方列表里的进程名，如 `tv.danmaku.bili`）在 Quantumult X 里都没有对应规则类型，会被丢弃并计入生成日志。当前丢弃数量：`Proxy` 151 条正则、`GlobalMedia` 32 条（25 条进程名 + 7 条正则）、`Direct` 3 条、`Google` 2 条、`AI` 1 条，其余分类为 0。
- **`GlobalMedia` 的上游是第三方仓库**：它不是从 bett-rules 转换来的，而是直接转换 LM-Firefly/Rules 的同名列表（2061 条，含 304 条 IPv4 与 200 条 IPv6 网段）。该上游未声明开源许可证，这里按原样引用并注明出处。
- **IP 规则会触发 DNS**：Quantumult X 没有 `no-resolve` 参数，IP 类规则遇到域名请求时会先做一次本地 DNS 查询。这是客户端限制，不是转换问题。
- **条数比原上游的同类规则集多**：`geolocation-!cn`、`geolocation-cn` 是覆盖面很广的集合，换成它们会让个别文件明显变大——`Proxy` 36,169 条、`Direct` 5,711 条，而按服务名整理的分类通常在几十到两千条之间。规则匹配是按类型和顺序走的，条数本身不是主要开销，但如果你只想覆盖特定站点，可以只引用需要的分类。
- **`Proxy` 里不放 IP 规则**：构建时如果出现 `IP-CIDR` / `IP6-CIDR` 会直接失败，IP 类规则统一由 `cn_ip` 承担，避免同一台机器上有两套国内 IP 判断互相抢匹配。
- **`cn_ip` 要排在 `Proxy` 之后引用**：它是 IP 类兜底（国内 IP 直连），放在中间会抢掉后面规则集里的 IP 规则。
- **`Bilibili` 要排在 `GlobalMedia` 之前引用**：`GlobalMedia` 里也含 `bilibili.com`、`acgvideo.com` 等条目，排在它后面这个分类会被抢先命中而失效。
- **`Proxy` 要排在所有分类之后引用**：它来自上游 `geolocation-!cn`（全部非中国大陆域名），里面有 **841 个单标签后缀**（`ac`、`uk`、`abbott` 这类 TLD 与品牌后缀），会命中该后缀下的所有子域。
- **`supplement/` 的作用**：上游没有、但本地需要保留的规则写在这里，例如支付、登录、私有 CDN 这类域名。生成时按「类型 + 值」合并并自动去重；如果某条规则后来被上游收录，它会自动被识别为重复而只保留一条。

## 更新方式

`.github/workflows/update.yml` 每天北京时间 12:30 运行一次，也可以手动触发。只有产物内容真的变了才会提交，规则没变化的日子不留空提交。`UPDATED` 记录的是该文件内容最后一次变化的时间（UTC+8），不是本次运行时间。

生成过程带校验：上游出现未知的规则类型、任一分类产出为空、或某个分类的规则数相比上次下降超过 30%，构建直接失败并且不提交，仓库保持上一次的完整规则集。

## 许可

本仓库的转换脚本与除 `GlobalMedia` 外的规则数据来自 [appshubcc/bett-rules](https://github.com/appshubcc/bett-rules)（GPL-3.0），以 **GPL-3.0** 发布，见 [LICENSE](LICENSE)。

`rules/GlobalMedia.list` 转换自 [LM-Firefly/Rules](https://github.com/LM-Firefly/Rules)，该仓库未声明许可证；如果上游后续补充许可条款，以上游为准。
