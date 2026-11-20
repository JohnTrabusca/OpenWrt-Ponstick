# SPDX-License-Identifier: GPL-2.0-only
# printvars.mk — `make -s -f Makefile -f src/omcid/identequiv/printvars.mk print-VAR`: one make variable's value, so
# ident_matrix.py builds omcid_identdump with the SAME sources and flags the tree's own omcid tests use — r657's tree included
# (its Makefile has the same variables; this file is passed by path, it need not exist in that tree).
print-%:
	@echo '$($*)'
