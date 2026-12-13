/* SPDX-License-Identifier: GPL-2.0-only */
OUTPUT_ARCH(mips)
ENTRY(_start)

SECTIONS
{
	. = 0x88000000;

	.text : {
		*(.text.boot)
		*(.text .text.*)
	}

	.rodata : ALIGN(4) {
		*(.rodata .rodata.*)
	}

	.data : ALIGN(4) {
		*(.data .data.*)
	}

	. = ALIGN(4);
	__bss_start = .;
	.bss : {
		*(.bss .bss.* COMMON)
	}
	. = ALIGN(4);
	__bss_end = .;

	/DISCARD/ : {
		*(.MIPS.abiflags)
		*(.reginfo)
		*(.note*)
		*(.comment)
		*(.eh_frame*)
	}
}
