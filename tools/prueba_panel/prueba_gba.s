.arm
_start: b go
.space 0xBC
go: mov r0,#0x04000000
 ldr r1,=0x0403
 strh r1,[r0]
 mov r2,#0x06000000
 mov r4,#0
y: mov r3,#0
x: ldr r5,=0x3C63
 eor r6,r3,r4
 tst r6,#8
 ldrne r5,=0x4884
 cmp r3,#4
 ldrlo r5,=0x16BF
 cmp r3,#236
 ldrhs r5,=0x16BF
 cmp r4,#4
 ldrlo r5,=0x155E
 cmp r4,#156
 ldrhs r5,=0x155E
 strh r5,[r2],#2
 add r3,r3,#1
 cmp r3,#240
 blo x
 add r4,r4,#1
 cmp r4,#160
 blo y
z: b z
