/* Windows x64 benchmark only. All out-of-line paths reach the original leaf.
   LEAF_* are distances from the public symbols in the validated COFF text.
   Only two straight-line leaves also have an in-loop reference. */
#include "distances.h"
.text

.macro map_args kind
.ifc \kind,premul
    movdqu (%rcx),%xmm0
    movdqu (%rdx),%xmm1
    movdqu (%r8),%xmm2
.else
    movq %rcx,%rdi
    movq %rdx,%rsi
.ifc \kind,affine
    movq %r8,%rdx
.endif
.endif
.endm

/* Keep 88 bytes of frame depth and identical home space across controls.
   The vector register profile uses XMM0..5. Only its mapping skips RDI/RSI.
   Never apply these reduced saves to an arbitrary buffer kernel. */
.macro model kind, distance, name, gpr, xmm, entry
.p2align 6
.space MODEL_PHASE, 0x90
.seh_proc model_\kind\()_\name
model_\kind\()_\name:
.if \gpr
    pushq %rdi
    .seh_pushreg %rdi
    pushq %rsi
    .seh_pushreg %rsi
    subq $72,%rsp
    .seh_stackalloc 72
.else
    subq $88,%rsp
    .seh_stackalloc 88
.endif
.if \xmm
    movdqu %xmm6,32(%rsp)
    .seh_savexmm %xmm6,32
    movdqu %xmm7,48(%rsp)
    .seh_savexmm %xmm7,48
.endif
    .seh_endprologue
    map_args \kind
    call \entry - \distance
.if \xmm
    movdqu 48(%rsp),%xmm7
    movdqu 32(%rsp),%xmm6
.endif
.if \gpr
    addq $72,%rsp
    popq %rsi
    popq %rdi
.else
    addq $88,%rsp
.endif
    ret
.seh_endproc
.endm

model affine, LEAF_affine, full, 1, 1, ENTRY_affine
model affine, LEAF_affine, no_xmm, 1, 0, ENTRY_affine
model premul, LEAF_premul, full, 1, 1, ENTRY_premul
model premul, LEAF_premul, no_xmm, 1, 0, ENTRY_premul
model premul, LEAF_premul, no_gpr, 0, 1, ENTRY_premul
model premul, LEAF_premul, no_saves, 0, 0, ENTRY_premul

/* The caller preserves the four registers once per batch even in the
   direct private-ABI control. All variants have this same outer frame. */
.macro enter name
.p2align 6
.globl \name
.seh_proc \name
\name:
    pushq %rdi
    .seh_pushreg %rdi
    pushq %rsi
    .seh_pushreg %rsi
    pushq %rbx
    .seh_pushreg %rbx
    pushq %r12
    .seh_pushreg %r12
    pushq %r13
    .seh_pushreg %r13
    pushq %r14
    .seh_pushreg %r14
    subq $72,%rsp
    .seh_stackalloc 72
    movdqu %xmm6,32(%rsp)
    .seh_savexmm %xmm6,32
    movdqu %xmm7,48(%rsp)
    .seh_savexmm %xmm7,48
    .seh_endprologue
.endm

.macro leave_batch
    movdqu 48(%rsp),%xmm7
    movdqu 32(%rsp),%xmm6
    addq $72,%rsp
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rsi
    popq %rdi
    ret
.seh_endproc
.endm

/* A fixed register setup, one direct CALL (or inlined body), one checksum.
   Expose the site so the driver can follow each rel32 in the linked image. */
.macro batch kind, name, distance, entry
    enter run_\kind\()_\name
    movq %rcx,%rbx
    movq %rdx,%r12
    movq %r8,%r13
    xorl %r14d,%r14d
    testq %rbx,%rbx
    jz .Ldone\@
.p2align 5
.Lloop\@:
.ifc \kind,affine
    movl %ebx,%ecx
    andl $31,%ecx
    movl $3,%edx
    movl $5,%r8d
.else
    movq %r12,%rcx
.ifc \kind,premul
    leaq 16(%r12),%rdx
    leaq 32(%r12),%r8
.else
    movq %r13,%rdx
.endif
.endif
.ifc \name,leaf
    map_args \kind
.endif
.ifc \name,inline
    map_args \kind
.endif
.globl site_\kind\()_\name
site_\kind\()_\name:
.ifc \name,public
    call \entry
.else
.ifc \name,leaf
    call \entry - \distance
.else
.ifc \name,inline
.ifc \kind,affine
    .byte INLINE_affine
.else
    .byte INLINE_premul
.endif
.else
    call model_\kind\()_\name
.endif
.endif
.endif
.ifc \kind,premul
    movq %xmm0,%rax
    psrldq $8,%xmm0
    movq %xmm0,%rcx
    addq %rcx,%rax
.endif
    addq %rax,%r14
    decq %rbx
    jnz .Lloop\@
.Ldone\@:
    movq %r14,%rax
    leave_batch
.endm

.macro straight kind, distance, entry
    batch \kind, public, \distance, \entry
    batch \kind, leaf, \distance, \entry
    batch \kind, inline, \distance, \entry
    batch \kind, full, \distance, \entry
    batch \kind, no_xmm, \distance, \entry
.endm
straight affine, LEAF_affine, ENTRY_affine
straight premul, LEAF_premul, ENTRY_premul
batch premul, no_gpr, LEAF_premul, ENTRY_premul
batch premul, no_saves, LEAF_premul, ENTRY_premul
batch swap_components, public, LEAF_swap_components, ENTRY_swap_components
batch swap_components, leaf, LEAF_swap_components, ENTRY_swap_components

/* Real clobber witness. The raw path uses the leaf's own ABI inside the
   protected batch. Never expose the private leaf as a Windows function. */
enter changed_registers
    movq %rcx,%r12
    movq %rcx,%rdi
    movl $16,%esi
    pcmpeqb %xmm6,%xmm6
    pxor %xmm7,%xmm7
    testl %edx,%edx
    jnz .Lraw
    movl $16,%edx
    call ENTRY_premultiply_rgba8
    jmp .Lcheck
.Lraw:
    call ENTRY_premultiply_rgba8 - LEAF_premultiply_rgba8
.Lcheck:
    xorl %eax,%eax
    cmpq %rdi,%r12
    setne %al
    cmpq $16,%rsi
    setne %cl
    movzbl %cl,%ecx
    leal (%rax,%rcx,2),%eax
    pcmpeqb %xmm0,%xmm0
    pcmpeqb %xmm6,%xmm0
    pmovmskb %xmm0,%ecx
    cmpl $65535,%ecx
    setne %cl
    movzbl %cl,%ecx
    leal (%rax,%rcx,4),%eax
    pxor %xmm0,%xmm0
    pcmpeqb %xmm7,%xmm0
    pmovmskb %xmm0,%ecx
    cmpl $65535,%ecx
    setne %cl
    movzbl %cl,%ecx
    leal (%rax,%rcx,8),%eax
    leave_batch
