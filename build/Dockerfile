# Dockerfile for SqueezeOS cross-compilation build environment
#
# We use i386/ubuntu:18.04 because SqueezeOS ARM cross-compilation requires
# 32-bit host tools. The original build environment was Ubuntu 8.04/10.04
# (32-bit); 18.04 (Bionic) is the newest Ubuntu LTS that ships an official
# i386 image and still provides the legacy packages needed by BitBake/Poky.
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
#       /bin/bash -c "cd /build/sources/squeezeos && . poky/oe-init-build-env && bitbake fab4-image"

FROM i386/ubuntu:18.04

LABEL maintainer="fdittgen-png"
LABEL description="SqueezeOS cross-compilation build environment for fab4 (Squeezebox Touch)"

# Avoid interactive prompts during package installation
ENV DEBIAN_FRONTEND=noninteractive

# Install build dependencies required by BitBake/Poky and the SqueezeOS build
# Notes on package changes from 14.04 -> 18.04:
#   - git-core is a transitional package, replaced by git
#   - python/python-dev renamed to python2/python2-dev (Python 2 still needed by BitBake)
#   - texi2html is no longer packaged separately; texinfo provides the same functionality
#   - locales package is needed explicitly for locale-gen
#   - cvs dropped from default repos; install from universe
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    python2 \
    python2-dev \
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
    help2man \
    gcc-multilib \
    g++-multilib \
    libgl1-mesa-dev \
    libglu1-mesa-dev \
    autoconf \
    automake \
    libtool \
    quilt \
    locales \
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
