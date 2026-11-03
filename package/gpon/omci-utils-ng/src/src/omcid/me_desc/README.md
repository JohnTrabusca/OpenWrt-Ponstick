# src/omcid/me_desc — omcid's ME descriptor tables

The class / attribute tables OUR omcid's model is generated from (`src/omcid/gen_model.py` → `omcid_model.c`; also
`gen_validate.py`, `gen_selfdesc.py`, `gen_cli_text.py`). The MIB viewer (`src/mib/gen_me_table.py`, its tests), the exec-diff
and fuzz tools (`tools/omcid_exec_diff/`, `tools/omcid_fuzz/`, `tools/omcid_coverage.py`) and the corpus gate's volatile-attribute
normaliser (`tools/corpus/corpus_gate.py`) read them here. They lived in `src/model/test/` until TASKS #672 deleted the service
model (W974; moved here by W978).

| file | what |
|---|---|
| `omcid751_me.json` | the 7.5.1 omcid's OWN compiled ME tables (classes, attribute sizes, formats, R/W/S, record VAs), extracted from stock2's binary by `medesc.py`; `make test-mib` re-derives it (when stock2's omcid is present) and compares |
| `omcid819_later.json` | TASKS #629: the later-G.988 attributes OUR omcid adds (MaxLinear omcid 8.19.3's descriptors) |
| `medesc.py` | the extractor |
