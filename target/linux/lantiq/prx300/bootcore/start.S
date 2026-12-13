/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Minimal open-source MIPS 4Kec Bootcore entry for MaxLinear/Intel PRX300.
 *
 * Loaded by U-Boot `secboot load_os 0x88000000 ...` as an uncompressed Legacy
 * uImage at 0x88000000. Configures NGI bus permissions for the interAptiv main
 * SoC and parks the 4Kec core in low-power WAIT state.
 */

	.section .text.boot, "ax", @progbits
	.set noreorder
	.set noat

	.globl _start
	.type _start, @function
_start:
	sync
	ehb

	/* Enter kernel mode with interrupts disabled (clear KSU, ERL, EXL, IE) */
	mfc0	$t0, $12
	lui	$at, 0x1000
	ori	$at, $at, 0x001f
	or	$t0, $t0, $at
	xori	$t0, $t0, 0x001f
	mtc0	$t0, $12
	ehb

	/* Clear CP0 Cause */
	mtc0	$zero, $13
	ehb

	/* Use an uncached KSEG1 stack 64 KiB above load address (0x88000000) */
	lui	$sp, 0xa801
	ori	$sp, $sp, 0x0000

	/* Zero .bss if non-empty */
	la	$t0, __bss_start
	la	$t1, __bss_end
1:
	beq	$t0, $t1, 2f
	nop
	sw	$zero, 0($t0)
	b	1b
	addiu	$t0, $t0, 4
2:
	/* Run C NGI permission initialization */
	jal	bootcore_main
	nop

	/* Park 4Kec forever in low-power sleep */
	sync
	ehb
3:
	wait
	b	3b
	nop

	.size _start, . - _start
