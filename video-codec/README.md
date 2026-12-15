# BC-250 VA-API video codec

The toolkit installs the verified `v0.5.6` release from
[`simpmix/bc250-encoding-decoding-fix`](https://github.com/simpmix/bc250-encoding-decoding-fix).

The driver provides VA-API H.264 and HEVC encoding, decoding, and video
processing. Encoding uses Vulkan compute. Decoding uses the BC-250 CPU through
the VA-API interface.

## Commands

Run the toolkit as the logged-in user:

```bash
./bc250-toolkit.sh video-codec
./bc250-toolkit.sh video-codec-status
./bc250-toolkit.sh video-codec-test
./bc250-toolkit.sh video-codec-install
./bc250-toolkit.sh video-codec-remove
```

After confirming the installation, the toolkit asks whether to include the
optional 32-bit companion for Steam and Remote Play. Declining installs or
repairs only the standard 64-bit runtime. The installer downloads the source
at the pinned `v0.5.6` commit, verifies its
SHA-256 digest, validates its archive layout, and builds it against the active
SteamOS image. The managed environment retains the compute H.264 and HEVC
backends. Both optional libx264/libx265 adapters are built: upstream now uses
runtime `dlopen` probing rather than hard-linked codec SONAMEs. Their full
implementations are compiled only if matching pkg-config modules and headers
are already available for that architecture; otherwise upstream builds stubs.
The toolkit does not install optional CPU-codec development packages. To opt
in per application after building with those headers, set
`BC250_H264_BACKEND=x264` or `BC250_HEVC_BACKEND=x265` for that process.
Dynamic probing does not guarantee compatibility with every codec ABI, so
rebuild and retest after SteamOS library updates. Before activation, it verifies the ELF architecture, dynamic
dependencies, shaders, license, README, and a locally generated payload
manifest. When selected, it separately builds and verifies an ELF32/i386
driver with no text relocations and executes a 32-bit VA-API initialization
probe before activation. Both drivers must remain free of hard-linked libx264
and libx265 dependencies. The installer inventories all 17 reviewed compute
shaders, including the five HEVC shaders and tone-mapping shader, and rejects
missing or unexpected source shaders before building.

The pinned release also includes multilib runtime library search paths and
DMA-BUF, Vulkan image-view, pthread and encoder-buffer lifecycle fixes. These
upstream fixes are included by building the full pinned source, not by swapping
in a prebuilt driver. The x265 CMake option must remain enabled even when its
headers are absent: this release's HEVC code calls the adapter's fallback stubs.

When required build headers or tools are missing, the installer temporarily
unlocks the SteamOS root filesystem, installs signed packages with `pacman`,
and restores the original read-only state. It force-repairs the concrete
development packages because SteamOS can retain package records after removing
their headers. Failed probes identify the exact command, header, pkg-config
module, or compiler/link check that remains unavailable. Runtime files remain
in persistent storage. The optional build installs signed `lib32-libva`,
`lib32-libdrm`, `lib32-vulkan-icd-loader`, `lib32-vulkan-radeon`,
`lib32-glibc`, and `lib32-gcc-libs` packages.

The build-only `cmake` and `vulkan-headers` packages (about 160 MiB with
cmake's libraries) are never installed into the root filesystem. When SteamOS
lacks them, the installer downloads the signature-verified packages from the
active SteamOS channel, unpacks them into a root-only temporary directory under
`/var/tmp` on the home partition, and deletes it after the build.

Runtime files are physically stored in
`/var/lib/bc250-control/video-codec/runtime`, which the toolkit's storage
setup can offload to SteamOS's large persistent `/home` partition. The
installer exposes that runtime at the upstream SteamOS path `/var/lib/bc250`
with a managed symlink. Thus the driver and shaders are available as
`/var/lib/bc250/dri/bc250_drv_video.so` and `/var/lib/bc250/shaders/` without
duplicating them. If selected, the 32-bit driver is
`/var/lib/bc250/dri32/bc250_drv_video.so`. A colon-separated libva search path
lets each process skip the incompatible ELF class and load its matching
driver. Both architectures use the same SPIR-V shaders. The managed environment files are
`/etc/environment.d/90-bc250-video-codec.conf` and
`/etc/profile.d/zz-bc250-video-codec.sh`. The late-loading shell profile is
intentional: SteamOS provides `/etc/profile.d/libva.sh`, which otherwise resets
the selected driver to `radeonsi` after the toolkit profile is read. The
atomic-update keep list `/etc/atomic-update.conf.d/bc250-video-codec.conf`
explicitly preserves both configuration files and the `/var/lib/bc250`
compatibility link across SteamOS image updates. The link target remains backed
by persistent `/home` storage.

Sign out or reboot after installation or removal. New processes then use the
new VA-API selection.

Test the selected driver explicitly:

```bash
source /etc/profile.d/zz-bc250-video-codec.sh
vainfo --display drm --device /dev/dri/renderD128
./bc250-toolkit.sh video-codec-test
```

The installer runs initialization plus an eight-frame FFmpeg H.264 VA-API
encode/decode test against the staged runtime before changing the system
environment. It also checks relocated symbols with `ldd -r`; failed validation
leaves the previous runtime active.

## Scope

The toolkit always installs the 64-bit runtime in persistent storage and can
optionally install its 32-bit companion. It does not
replace the stock `radeonsi_drv_video.so`, install runtime files into `/usr`,
install the upstream audio module, or enable the upstream Sunshine boot
redirect. Signed source-build prerequisite packages remain subject to SteamOS
system-update replacement.

Applications that discard VA-API environment selection, including some
capability-enabled Sunshine installations, can require upstream-specific
configuration. Review the upstream documentation before applying a global
driver redirect.

## License

The downloaded driver, shaders, and upstream tools use GPL-3.0-only. The
installed runtime retains the upstream license and README. The pinned source
commit is `4a01ac37efad9bfc382401fa1850ac554a755818`; source archive SHA-256 is
`e7e2d517b5d1fdcb85d0d11317c97c8756f4d0566784a6dd438babbef7c9ae6e`.
