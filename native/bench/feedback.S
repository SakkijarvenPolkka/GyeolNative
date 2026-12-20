# Optional Linux SysV reference. The private leaf preserves XMM1/XMM2.
# Same initial values, recurrence and i64 checksum as feedback.gy.
.file "feedback.S"
.text
.globl feedback
.type feedback,@function
feedback:
    movdqu state(%rip), %xmm0
    movdqu stride(%rip), %xmm1
    movdqu armor(%rip), %xmm2
    test %rdi,%rdi
    jle .Lresult
    sub $8,%rsp
    .p2align 4
.Lloop:
#ifdef BARE
    paddw %xmm1,%xmm0
    psubusw %xmm2,%xmm0
#else
    call step_leaf
#endif
    sub $1,%rdi
    jne .Lloop
    add $8,%rsp
.Lresult:
    movq %xmm0,%rax
    psrldq $8,%xmm0
    movq %xmm0,%rcx
    lea (%rcx,%rcx,2),%rcx
    add %rcx,%rax
    ret
.size feedback,.-feedback

#ifndef BARE
.type step_leaf,@function
step_leaf:
    paddw %xmm1,%xmm0
    psubusw %xmm2,%xmm0
    ret
.size step_leaf,.-step_leaf
#endif
.section .rodata
.p2align 4
state: .short 1,2,3,4,5,6,7,8
stride: .short 17,19,23,29,31,37,41,43
armor: .short 3,5,7,11,13,17,19,23
.section .note.GNU-stack,"",@progbits
