/* GNU as, Linux x64. These are reads of the generated symbols. */
.include "layout.inc"

.section .rodata
.balign 8
.globl exported_layout
exported_layout:
    .quad GYEOL_SIZE_PACKET, GYEOL_ALIGN_PACKET
    .quad GYEOL_OFFSET_PACKET_TAG, GYEOL_OFFSET_PACKET_FLAGS
    .quad GYEOL_OFFSET_PACKET_LENGTH, GYEOL_OFFSET_PACKET_SAMPLE, GYEOL_OFFSET_PACKET_CRC
    .quad GYEOL_SIZE_MARKER, GYEOL_ALIGN_MARKER
    .quad GYEOL_OFFSET_MARKER_CODE, GYEOL_OFFSET_MARKER_VALUE, GYEOL_OFFSET_MARKER_TAIL

.text
.globl read_length
read_length:
    movl GYEOL_OFFSET_PACKET_LENGTH(%rdi), %eax
    ret
.section .note.GNU-stack,"",@progbits
