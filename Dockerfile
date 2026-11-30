# =============================================================================
# ESTÁGIO BASE
# Imagem Python 3.13 slim (Debian Trixie) com GDAL instalado via repos Debian.
# =============================================================================
FROM python:3.13-slim AS base

# -----------------------------------------------------------------------------
# Variáveis de ambiente do build
# -----------------------------------------------------------------------------
ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONIOENCODING=utf-8 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app
    
# -----------------------------------------------------------------------------
# Dependências de sistema
# Instaladas em uma única camada RUN para minimizar o número de layers.
# -----------------------------------------------------------------------------
RUN apt-get update && apt-get install -y --no-install-recommends \
        gdal-bin \
        libgdal-dev \
        libgeos-dev \
        libproj-dev \
        libspatialindex-dev \
        python3-dev \
        build-essential \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*

# =============================================================================
# DEPENDÊNCIAS PYTHON
# O GDAL Python deve ter versão idêntica ao GDAL do sistema; por isso a versão
# é detectada dinamicamente com gdal-config antes do pip install.
# =============================================================================
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
 && GDAL_VERSION=$(gdal-config --version) \
 && pip install --no-cache-dir "GDAL==${GDAL_VERSION}" \
 && pip install --no-cache-dir -r /app/requirements.txt

# =============================================================================
# SCRIPTS DA APLICAÇÃO
# O WORKDIR /app é criado automaticamente pelo Docker se não existir.
# Apenas a pasta scripts/ é copiada — dados e configs são montados em runtime
# via volumes definidos no docker-compose.yml.
# =============================================================================
WORKDIR /app
COPY . /app

# Comando padrão; pode ser sobrescrito pelo campo "command" do docker-compose.
#CMD ["python", "scripts/Zonal_shp.py"]