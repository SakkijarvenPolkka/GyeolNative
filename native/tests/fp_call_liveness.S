/* x86-64, GNU assembler syntax. A legal hostile caller-saved clobber
   and a native caller that checks every nonvolatile register it seeds. */
.text
.globl g5_blast
g5_blast:
    movl %esp, %eax
    andl $15, %eax
    cmpl $8, %eax
    jne .Lbad_stack
#ifdef _WIN32
    leaq 17(%rcx,%rcx,4), %rax
    /* A Windows callee owns all four home slots. */
    movq %rax, 8(%rsp)
    movq %rax, 16(%rsp)
    movq %rax, 24(%rsp)
    movq %rax, 32(%rsp)
#else
    leaq 17(%rdi,%rdi,4), %rax
    movl $0x11, %edi
    movl $0x22, %esi
#endif
    movl $0x33, %ecx
    movl $0x44, %edx
    movl $0x55, %r8d
    movl $0x66, %r9d
    movl $0x77, %r10d
    movl $0x88, %r11d
#ifdef _WIN32
    .irp r,0,1,2,3,4,5
#else
    .irp r,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
#endif
        pcmpeqd %xmm\r, %xmm\r
        psllq $\r, %xmm\r
    .endr
    ret
.Lbad_stack:
    movabsq $0x8000000000000000, %rax
    ret

/* Use distinct high and low words: a truncated save must fail. */
.macro stamp reg,bit
    movabsq $(0x1357246886543200+\bit), %\reg
.endm
.macro loss reg,bit
    stamp r10,\bit
    xorl %ecx,%ecx
    cmpq %r10,%\reg
    setne %cl
    shll $\bit,%ecx
    orl %ecx,%eax
.endm
#ifdef _WIN32
.macro tag n
    movabsq $(0x123456789abcde00+\n), %r10
    movq %r10,%xmm0
    movabsq $(0x76543210fedcba00+\n), %r10
    movq %r10,%xmm1
    punpcklqdq %xmm1,%xmm0
.endm
#endif

/* g5_watch(callback, x, expected). Bits 0..7 indicate GPR damage,
   8..17 indicate Win64 XMM6..15 damage, bit 18 means a wrong result.
   SysV has no nonvolatile XMM registers. */
.globl g5_watch
g5_watch:
    pushq %rbx
    pushq %rbp
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
#ifdef _WIN32
    pushq %rdi
    pushq %rsi
    subq $200,%rsp
    movq %rcx,%rax
    movq %rdx,%rcx
    movq %r8,192(%rsp)
    .irp n,6,7,8,9,10,11,12,13,14,15
        movdqu %xmm\n, 32+16*(\n-6)(%rsp)
        tag \n
        movdqa %xmm0,%xmm\n
    .endr
    stamp rdi,6
    stamp rsi,7
#else
    subq $8,%rsp
    movq %rdi,%rax
    movq %rsi,%rdi
    movq %rdx,(%rsp)
#endif
    stamp rbx,0
    stamp rbp,1
    stamp r12,2
    stamp r13,3
    stamp r14,4
    stamp r15,5
    testq %rax,%rax
    jne .Linvoke
    leaq .Lbroken(%rip),%rax
.Linvoke:
    call *%rax
#ifdef _WIN32
    cmpq 192(%rsp),%rax
#else
    cmpq (%rsp),%rax
#endif
    setne %al
    movzbl %al,%eax
    shll $18,%eax
    loss rbx,0
    loss rbp,1
    loss r12,2
    loss r13,3
    loss r14,4
    loss r15,5
#ifdef _WIN32
    loss rdi,6
    loss rsi,7
    .irp n,6,7,8,9,10,11,12,13,14,15
        tag \n
        pcmpeqb %xmm\n,%xmm0
        pmovmskb %xmm0,%ecx
        cmpl $65535,%ecx
        setne %cl
        movzbl %cl,%ecx
        shll $(\n+2),%ecx
        orl %ecx,%eax
        movdqu 32+16*(\n-6)(%rsp),%xmm\n
    .endr
    addq $200,%rsp
    popq %rsi
    popq %rdi
#else
    addq $8,%rsp
#endif
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rbp
    popq %rbx
    ret

/* Negative control, private to the restoring wrapper. Only upper
   halves are cleared so a low-half-only comparison cannot pass. */
.Lbroken:
    .irp r,ebx,ebp,r12d,r13d,r14d,r15d
        movl %\r,%\r
    .endr
#ifdef _WIN32
    movl %edi,%edi
    movl %esi,%esi
    .irp n,6,7,8,9,10,11,12,13,14,15
        movq %xmm\n,%xmm\n
    .endr
#endif
    xorl %eax,%eax
    ret
#ifdef _WIN32
.section .drectve,"yn"
.ascii " -export:g5_blast -export:g5_watch"
#else
.section .note.GNU-stack,"",@progbits
#endif
