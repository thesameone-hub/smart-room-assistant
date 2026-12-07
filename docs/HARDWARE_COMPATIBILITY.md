# Hardware compatibility

| Configuration | Evidence/status |
|---|---|
| Direct-I2C/Dany-ESP CGDN1, panel B/lcd_id1, 4MB | Stock 4.8.5 upgrade path remains unqualified for direct stock users; private maintainer builds ran on this board class, while this sanitized `v1.0.0-rc3` public source tree still requires hardware verification |
| Panel A/1-bpp software branch | Software support exists; hardware-unverified/experimental |
| Maintained external installer, Lite HW0001/stock4.5.8 | Upstream reports experimental complete installation; not proof of project migration or stock4.8.5 compatibility |
| Other stock versions/boards | No supported project install claim without separate evidence |
| Coprocessor/UART families, other models or changed partitions/bootloader | Unsupported by this guide |

160×128 logical display and existing panel transforms are preserved. Compile/host/API checks do not establish physical readability, gestures, sleep or hardware recovery. Record evidence by exact public revision/profile without personal identifiers.
