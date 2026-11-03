# omci-utils-ng

Peter-Pon 固件中的 GPON 用户态程序：我们自己的 `omcid`、状态守护进程 `omci_ngd`，以及围绕它们的工具——这些工具合并为一个
静态程序 `/usr/sbin/omng`。每个工具保留原来的路径（指向 `omng` 的链接）和原来的参数。

| 程序 | 作用 |
|---|---|
| `omcid` | 应答 OLT 的 OMCI 消息并应用 ISP 规则；独立程序 `/usr/sbin/omcid` |
| `omci_ngd` | 跟随 omcid 的事件，写出 LuCI 显示的状态文件；独立程序 |
| `config_onu` | 在启动时和从 LuCI 应用 GPON 设置 |
| `monitor` | 监视 PON 链路并在出错时恢复 |
| `sfp_i2c` | 路由器读取的 SFP EEPROM |
| `onu`、`optic`、`ocal`、`otop`、`gtop`、`gexdump`、`omci_simulate` | GPON 驱动的命令行工具 |
| `omci_rules`、`vlan_injector` | 检查、显示和修改 omcid 应用的 ISP 规则 |
| `omci_pipe`、`ocal_pipe` | 向 omcid 和 ocal 发送命令 |
| `omci_trace`、`omci_mib` | OMCI 消息记录和运营商下发的完整配置 |

`omng --list` 列出所有工具。状态文件：`/var/run/omci-ng/*.json`。

构建和测试（在项目目录中）：

```
make -C omci-utils-ng release
make -C omci-utils-ng test
```
