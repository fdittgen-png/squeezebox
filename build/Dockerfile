# Dockerfile for SqueezeOS cross-compilation build environment
#
# The original SqueezeOS build environment was Ubuntu 8.04/10.04 (32-bit).
# Since ubuntu:10.04 is no longer available on Docker Hub, we use ubuntu:14.04
# (i386) as the closest working alternative that supports the required
# toolchain and BitBake version.
#
# Build:
#   docker build -t squeezeos-build build/
#
# Run interactive shell:
#   docker run -it --rm -v $(pwd)/sources:/build/sources \
#       -v $(pwd)/output:/build/output squeezeos-build
#
# Build firmware:
#   docker run --rm -v $(pwd)/sources:/build/sources \
#       -v $(pwd)/output:/build/output squeezeos-build \
#       /bin/bash -c "cd /build/sources/squeezeos && source poky/oe-init-build-env && bitbake fab4-image"

FROM i386/ubuntu:14.04

LABEL maintainer="fdittgen-png"
LABEL description="SqueezeOS cross-compilation build environment for fab4 (Squeezebox Touch)"

# Avoid interactive prompts during package installation
ENV DEBIAN_FRONTEND=noninteractive

# Install build dependencies required by BitBake/Poky and the SqueezeOS build
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    git-core \
    python \
    python-dev \
    texinfo \
    diffstat \
    chrpath \
    libsdl1.2-dev \
    gawk \
    wget \
    curl \
    subversion \
    cvs \
    cpio \
    unzip \
    texi2html \
    help2man \
    gcc-multilib \
    g++-multilib \
    libgl1-mesa-dev \
    libglu1-mesa-dev \
    autoconf \
    automake \
    libtool \
    quilt \
    && rm -rf /var/lib/apt/lists/*

# Set locale to avoid BitBake warnings
RUN locale-gen en_US.UTF-8
ENV LANG=en_US.UTF-8
ENV LC_ALL=en_US.UTF-8

# Create build directories
RUN mkdir -p /build/sources /build/output /build/downloads

WORKDIR /build

# BitBake environment variables
ENV MACHINE=fab4
ENV DISTRO=poky
ENV BB_NUMBER_THREADS=4
ENV PARALLEL_MAKE="-j4"

# Clone SqueezeOS sources on build (or mount them via volume)
# To clone at build time, uncomment:
# RUN git clone -b public/9.0 https://github.com/ralph-irving/squeezeos.git /build/sources/squeezeos
# RUN git clone https://github.com/ralph-irving/squeezeos-squeezeplay.git /build/sources/squeezeos-squeezeplay

# Build steps (run interactively or via docker-compose):
# 1. cd /build/sources/squeezeos
# 2. source poky/oe-init-build-env
# 3. bitbake fab4-image
# 4. Output image will be in /build/sources/squeezeos/build/tmp/deploy/images/

CMD ["/bin/bash"]
