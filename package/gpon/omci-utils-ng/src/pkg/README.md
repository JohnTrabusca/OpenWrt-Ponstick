# omci-utils-ng

The GPON userland of the Peter-Pon image: our `omcid`, the status daemon `omci_ngd`, and the tools around them, which are
one static program, `/usr/sbin/omng`. Each tool keeps its old path (a link to `omng`) and its old arguments.

| program | what it does |
|---|---|
| `omcid` | answers the OLT's OMCI messages and applies the ISP rules; its own program, `/usr/sbin/omcid` |
| `omci_ngd` | writes the status files LuCI shows, following omcid's events; its own program |
| `config_onu` | applies the GPON settings at boot and from LuCI |
| `monitor` | watches the PON link and recovers it |
| `sfp_i2c` | the SFP EEPROM your router reads |
| `onu`, `optic`, `ocal`, `otop`, `gtop`, `gexdump`, `omci_simulate` | the GPON drivers' command-line tools |
| `omci_rules`, `vlan_injector` | check, show and change the ISP rules omcid applies |
| `omci_pipe`, `ocal_pipe` | send commands to omcid and ocal |
| `omci_trace`, `omci_mib` | the OMCI message log and the operator's whole set-up |

`omng --list` names every tool. Status files: `/var/run/omci-ng/*.json`.

Build and test (from the project tree):

```
make -C omci-utils-ng release
make -C omci-utils-ng test
```
