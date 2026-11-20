vendor_exec_diff fixtures (TASKS #589 step 0, W761 sec 11.2)
============================================================

This directory holds the canned driver replies the fakedev shim serves to a vendor CLI. The shim reads them
from the per-case chroot at /fix (vendor_exec_diff.py assembles /fix from here / from defaults):

  /fix/mode                    one line: "fixed" (default) or "fuzz <seed>"
  /fix/cli/<dev>.<verb>.txt    CLI reply text for `onu`/`optic` CLI verbs (dev = onu|optic); copied over p_data,
                               length = n+1, error = 0. A missing file answers "errorcode=-1 " (the driver's arm).
  /fix/ior/<reqhex>.bin        the _IOC_SIZE reply bytes for a typed _IOR/_IOWR request (reqhex = lowercase, no 0x).
                               A missing file is zero-filled (the W761 sec 11.1 baseline this chunk uses).
  /fix/force/<reqhex>          optional: a decimal int forced into exchange.error, to drive a handler's failure path.

STATE OF THIS CHUNK (the harness CORE, two lowest-risk shapes): the proven cases use the ZERO-FILLED default for
otop's typed reads (no ior/*.bin needed) and drove omci_usock_server's socket directly (no fixtures; that tool is RETIRED
since 2026-10-15, vendor_exec_diff.py RETIRED). Per-case
fixtures (real goi_config/MM shapes for otop's float maths, CLI reply corpora for onu/optic) land with the
per-binary replacements in the later #589 steps.
