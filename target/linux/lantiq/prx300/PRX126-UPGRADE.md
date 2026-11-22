# PRX126 / PRX300 SFP+ 外置迁移升级说明

本文档说明如何使用外置脚本 `prx126-upgrade.sh`，从 **原厂固件（MaxLinear `0.0.7` / `0.0.9` / BFW 等 Linux 4.9）** 或 **8311 社区固件（`openwrt-xgspon-8311`）** 安全升级到本 OpenWrt 6.18 固件（`maxlinear,prx126-sfp-pon`）。

---

## 1. 适用范围与前提

- **适用设备**：基于 MaxLinear **PRX300 / PRX126** SoC 的 SFP+ 光模块棒子（`/proc/mtd` 包含 `system_sw` 分区，如 PRX126）。**不适用于 Lantiq Falcon（MA5671A / G-010S-P）等机型**。
- **支持源系统**：
  - 原厂固件（`XM_P00_0.07` / `XM_P00_0.09` / 电信 BFW 等，运行 OpenWrt 19.07 / 22.03 + Linux 4.9）
  - 8311 固件（包含默认无持久化 RAM 模式，以及开启 `8311_persist_root=1` 的持久化模式）
  - 本固件自身（OpenWrt 6.18，也可直接用内置 `sysupgrade` 在 A/B 分区间交替升级）
- **为什么需要外置脚本**：原厂与 8311 固件存在 `board_name` 不一致（`intel,prx126-sfp-pon` vs `maxlinear,prx126-sfp-pon`）、旧分区空间不足（如原厂 `kernel` 仅 2.4 MiB）、`rootfs_data` 占用导致 `ubirmvol` 报忙碌、8311 默认 `bootcmd` 每次启动清空 `rootfs_data`（`ubi remove rootfs_data`）等问题，不能直接运行原厂自带的 `sysupgrade`。

---

## 2. 上传文件到棒子

请确保棒子的 `/tmp` 可用空间至少 **24 MiB**，并在宿主机使用 `scp -O`（兼容旧版 Dropbear）将脚本和固件上传至棒子的 `/tmp/`：

```sh
scp -O prx126-upgrade.sh root@<棒子IP>:/tmp/prx126-upgrade.sh
scp -O openwrt-lantiq-prx300-maxlinear_prx126-sfp-pon-squashfs-sysupgrade.bin root@<棒子IP>:/tmp/sysupgrade.bin
```

登录棒子后赋予可执行权限（或直接用 `sh` 运行）：

```sh
chmod +x /tmp/prx126-upgrade.sh
```

---

## 3. 升级前干跑校验（强烈推荐）

在真正写入闪存前，先使用 `--validate` 参数校验固件完整性、查看当前 UBI 扩容计划与将要保留的 IP：

```sh
sh /tmp/prx126-upgrade.sh --validate /tmp/sysupgrade.bin
```

重点核对输出的 **PRX126 Upgrade Plan** 摘要：
- `Source OS` 与 `Active Bank`：当前运行分区（例如 `A` 或 `B`）。
- `Target Bank`：将写入的**对侧非活动分区**（例如活动为 `A`，则写入 `B`）。
- `Flash Mode`：`stage2`（`rootfs_data` 已挂载，如原厂 / `8311_persist_root=1`）或 `direct`（无持久化 `rootfs_data`，如默认 8311）。
- `Kernel` / `RootFS`：自动对目标分区规划至少 **6 MiB（`6291456` B）kernel** 和 **10 MiB（`10485760` B）rootfs**。
- `U-Boot bootcmd`：若检测到 8311 的 `ubi remove rootfs_data`，会提示 `WILL RESET ... -> 'run flash_flash'`。
- `Management IP`：默认显示将自动保留的当前管理 IP/掩码与网关。

---

## 4. 分场景升级步骤

### 4.1 从原厂固件（`0.0.7` / `0.0.9` / BFW）升级

原厂系统挂载了 `rootfs_data` 到 `/overlay`，脚本会自动选用 **`stage2`** 模式（经 `procd` 切入 ramfs 后安全卸载 `rootfs_data`、扩容非活动 UBI 卷、写入新系统并在最后切换 U-Boot 启动槽位），完成后自动重启：

```sh
# 默认：交互确认后刷入非活动分区，并保留当前管理 IP/掩码/网关
sh /tmp/prx126-upgrade.sh /tmp/sysupgrade.bin
```

- 如果希望同时从原厂 UCI 尝试迁移已知基础 PON 参数（`gpon.ploam.nSerial` / `omci.default.mib_file` 等）：
  ```sh
  sh /tmp/prx126-upgrade.sh --migrate-pon /tmp/sysupgrade.bin
  ```
- 如果希望新系统以纯净默认管理地址 **`192.168.1.1/24`** 启动（不保留原管理 IP）：
  ```sh
  sh /tmp/prx126-upgrade.sh --no-keep-ip /tmp/sysupgrade.bin
  ```

> **提示**：进入 `stage2` 后 SSH 会立即断开属于正常现象，之后会先完成擦写并重格式化新的 UBIFS overlay，初次启动通常需要 **60～90 秒**，请等待网卡重新上线后再连接。

### 4.2 从 8311 固件升级

- **默认 8311（未挂载 `rootfs_data`）**：脚本自动使用 **`direct`** 模式直接在当前会话完成 UBI 扩容与写入。写入通过校验和确认无误后，会自动将 `8311` 的 `bootcmd`（含 `ubi remove rootfs_data`）重置为 `run flash_flash`，并切换到目标分区。
- **持久化 8311（`8311_persist_root=1`）**：脚本自动改走 **`stage2`** ramfs 模式完成刷写。

建议命令（非交互直接完成写入并重启，同时迁移 `8311_*` 环境变量中的 PON 身份参数）：

```sh
sh /tmp/prx126-upgrade.sh -y -r --migrate-pon /tmp/sysupgrade.bin
```

开启 `--migrate-pon` 时会自动读取以下 `8311_*` U-Boot 环境变量并写入新版 `/etc/config/gpon`（`gpon.onu.*`）：
- `8311_gpon_sn` → `gpon.onu.nSerial`
- `8311_vendor_id` → `gpon.onu.vendor_id`
- `8311_equipment_id` → `gpon.onu.equipment_id`
- `8311_hw_ver` → `gpon.onu.ont_version`
- `8311_sw_verA` / `8311_sw_verB` → `gpon.onu.omcid_version` / `gpon.onu.omcid_version2`
- `8311_loid` / `8311_lpwd` → `gpon.onu.omci_loid` / `gpon.onu.omci_lpwd`
- `8311_lct_vlan`（`1..4094`）→ `gpon.onu.mgmt_vlan`
- `8311_mib_file`（仅当目标固件 `/etc/mibs/` 中存在对应文件名时生效）→ `gpon.onu.mib_file`

### 4.3 后续日常升级（切入 OpenWrt 6.18 之后）

成功迁移到 OpenWrt 6.18 后，日常升级不再需要本外置脚本，直接使用标准 **`sysupgrade`**（或 LuCI Web 页面「系统 → 备份/升级」）即可：

```sh
sysupgrade /tmp/openwrt-lantiq-prx300-maxlinear_prx126-sfp-pon-squashfs-sysupgrade.bin
```

系统会自动在 **Bank A ↔ Bank B** 之间交替刷写非活动分区，并在空间不足时智能调整卷大小且保留配置。

---

## 5. 参数速查表

| 参数 | 说明 |
| --- | --- |
| `-v`, `--validate` | 仅校验镜像并打印 UBI/网络/PON 迁移计划，不写闪存 |
| `-y`, `--yes` | 跳过交互确认提示，直接执行 |
| `-r`, `--reboot` | `direct` 模式下升级完成后自动重启（`stage2` 模式固定自动重启） |
| `--bank <A\|B>` | 手动指定目标分区（默认为对侧非活动分区；`direct` 模式拒绝覆盖当前活动分区） |
| `--ip <ADDR>` | 手动指定新系统首次启动的管理 IPv4 地址（支持带前缀如 `192.168.11.119/24`） |
| `--netmask <MASK>` | 手动指定管理子网掩码（如 `255.255.255.0`） |
| `--gateway <GW>` | 手动指定管理默认网关 IPv4 地址 |
| `--no-keep-ip` | 不保留当前管理 IP，新系统使用默认 `192.168.1.1/24` |
| `--migrate-pon` | 开启 PON 身份参数迁移到 `gpon.onu.*`（默认关闭） |
| `--no-migrate-pon` | 关闭 PON 身份迁移（默认） |
| `--migrate-8311` | 强制从 `8311_*` U-Boot 环境变量读取网络与 PON 配置 |
| `--direct` | 强制使用 `direct` 模式（仅在 `rootfs_data` 未挂载时安全） |
| `--stage2` | 强制使用 `procd stage2` 模式 |
| `-h`, `--help` | 显示命令行帮助与示例 |

---

## 6. 安全机制与回退原厂说明

### 6.1 内置防变砖保护
1. **双分区隔离**：始终只写入非活动分区，原系统所在的活动分区 `kernel`/`rootfs` 保持原样不破坏。
2. **`bootcore` 自动补齐**：若目标槽位缺失或 `bootcore` 为空而当前槽位有效，自动克隆一份到目标槽位。
3. **写后只读哈希校验**：写入 `kernel` 和 `rootfs` 后均使用 `head -c <SIZE> /dev/ubi0_X` 逐字节回读并核对校验和；任一步失败会直接报错并中止，**不会修改 `commit_bank` / `active_bank`**，重启仍会回到原来的系统。
4. **安全环境写入**：仅在镜像写入及回读校验全部通过后，才重置 8311 `bootcmd`（如需要）、清理 `img_activate`、设置 `img_valid{A|B}=true`，并将 `commit_bank` 与 `active_bank` 切换到目标槽位。

### 6.2 如何回退到原厂或 8311（Linux 4.9）

由于目标 OpenWrt 6.18 固件始终刷在**对侧非活动分区**，原本的 `0.0.7` / `0.0.9` / `8311` 仍完整保留在另一槽位中。但需注意 **UBIFS 格式版本差异**：
- **OpenWrt 6.18** 会将共用数据卷 `rootfs_data`（通常为 `/dev/ubi0_3`）格式化为 **UBIFS v5（`w5/r0`）**；
- **原厂 / 8311 的 Linux 4.9 内核**最高仅支持 **UBIFS v4（`w4/r0`）**，直接切回旧分区时会因无法挂载 v5 `rootfs_data` 而落入串口 Failsafe。

回退步骤如下：
1. 在当前系统中切回旧槽位（假设旧系统在 Bank `A`，如果在 Bank `B` 则把 `A` 改为 `B`）：
   ```sh
   fw_setenv img_activate
   fw_setenv commit_bank A
   fw_setenv commit_bank A
   fw_setenv active_bank A
   ```
   > **注**：如需在重启前顺便先清空 `rootfs_data` 或重启后在旧系统的串口 Failsafe 中处理均可。
2. 如切回 Linux 4.9 后进入 Failsafe（或报 `ubifs_read_superblock: on-flash format version 5`）：
   - 在串口 Failsafe 执行清空卷头后重启，4.9 内核会自动按 v4 重建 `rootfs_data`：
     ```sh
     ubiupdatevol -t /dev/ubi0_3
     reboot -f
     ```
   - 或在 U-Boot 命令行中执行 `run reset_sysconfig` 再 `boot`。

---

## 7. 升级后快速验收命令

新系统启动后登录棒子，可执行以下只读命令核对状态：

```sh
uname -a
cat /proc/cmdline
fw_printenv commit_bank active_bank img_activate bootcmd
ubinfo -a | grep -E "Name:|Size:" -B 2
uci show network.lan
```

预期可看到：
- 内核为 `Linux OpenWrt 6.18.60`，`/proc/cmdline` 的 `rootfsname=` 指向刚刷入的新槽位（`rootfsA` 或 `rootfsB`）；
- `commit_bank` 与 `active_bank` 均为新槽位，`img_activate` 未定义，`bootcmd=run flash_flash`；
- 目标槽位 `kernel` ≥ `6.0 MiB`、`rootfs` ≥ `10.0 MiB`，且 `rootfs_data` 正常挂载于 `/overlay`；
- `network.lan.ipaddr` 为保留的管理 IP（如 `192.168.11.119/24`）或默认 `192.168.1.1/24`。
