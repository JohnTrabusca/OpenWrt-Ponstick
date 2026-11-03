/* SPDX-License-Identifier: GPL-2.0-only */
/* oracle_start.S — _start for uclibc_oracle: the uClibc crt1 shape (PIC, $gp from .cpload, __uClibc_main(main, argc, argv, 0, 0, rtld_fini, stack_end)). */
	.abicalls
	.text
	.globl __start
	.type __start,@function
	.ent __start
__start:
	.set noreorder
	bal 1f
	nop
1:	.cpload $31
	move $31, $0
	.set reorder
	lw $4, %got(main)($28)
	lw $5, 0($29)
	addiu $6, $29, 4
	li $7, 0
	and $29, -8
	addiu $29, $29, -32
	sw $0, 16($29)
	sw $2, 20($29)
	sw $29, 24($29)
	lw $25, %call16(__uClibc_main)($28)
	jalr $25
	nop
2:	b 2b
	.end __start
