# Resource data at wide file offsets

Use a separate archive to distribute large data beside a program. For a
single unsigned PE file, the packer can instead append the archive after
the last raw section. The original PE header, sections and loader-visible
image size stay unchanged. An overlay is ordinary file data. It cannot
extend a Windows code section or its range of relative addresses.

Run these commands from the native directory. Choose fresh output paths.

~~~sh
build/gyeol-linux-x64 build-many stdlib/resources.gy examples/resource_read.gy --target windows-x64 -o build/reader.exe
python3 -IBS bootstrap/resources.py -o build/library.gyd README.md docs/changes.md
python3 -IBS bootstrap/resources.py --exe build/reader.exe -o build/packed.exe README.md docs/changes.md
python3 -IBS bootstrap/resources.py --inspect build/packed.exe
~~~

On Windows run `build\packed.exe build/packed.exe 1 0 16` to read the
first 16 bytes of entry 1. Use `build/library.gyd` in place of the second
argument to read from the separate file. The example accepts a relative
file name, a zero-based index, a byte offset in the entry and a length.
Select a window small enough to fit in memory. The program uses
`resources.window` to check the range and `read_bytes_at` to fetch it.

The little-endian directory starts with the eight bytes `GYDATA01`, then
the number of entries and total payload length, then one more offset
than there are entries. Numbers use eight bytes and must fit a signed
nonnegative file position. Offsets are relative to the payload. The first
is zero and the last equals the payload length. Adjacent equal offsets
denote empty entries. The packer checks the complete directory. The
reader only fetches metadata needed for the chosen range. Keep files
stable during reading. There is no authentication or compression.

The packer refuses pre-existing output and an input PE with an existing
overlay. Signatures and installers may rely on the original file length.
Use a separate archive for signed programs or when the host loader
rejects a large file. Run `python3 -IBS tests/resources64.py --large`
to check real reads across 4 GiB. On filesystems without sparse support
this can require several GiB of storage. The default test also launches
the small packed reader on Windows.
