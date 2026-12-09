# E5C — native PlatformIO firmware adapter

Build the committed upstream PlatformIO Core source wheel using the existing verified source recipe. Run two canonical bare-metal AVR/Uno fixture builds with a pinned atmelavr platform and AVR toolchain version, in distinct local build directories. Cross-check native Intel HEX records, checksums, flash bounds, AVR ELF header, revision marker, and binary extracted from ELF with avr-objcopy. Stage the exact HEX bytes, require explicit receipt approval, and reject stale inputs. Preserve native evidence and package list.

The fixture is intentionally narrow: no user-supplied executable build scripts, arbitrary firmware projects, device flashing, hardware execution, debugger, simulator, firmware editor or production qualification. Package installation uses the network and trusted upstream registries; transitive dependencies are recorded but not all hash-pinned. E5D will extend artifact management and export. CI pending.
