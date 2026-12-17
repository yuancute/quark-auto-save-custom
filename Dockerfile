ARG BASE_IMAGE=cp0204/quark-auto-save:latest
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.source="https://github.com/yuancute/quark-auto-save-custom"
LABEL org.opencontainers.image.description="Customized quark-auto-save with regex presets, file selection, PanSou isolation, and reliable OpenList/Alist local sync"

# Apply custom enhancements cleanly on top of upstream quark-auto-save
COPY overlay/media_filters.py /app/media_filters.py
COPY overlay/transfer_preview.py /app/transfer_preview.py
COPY overlay/quark_auto_save.py /app/quark_auto_save.py
COPY overlay/regex_presets.py /app/regex_presets.py
COPY overlay/app/run.py /app/app/run.py
COPY overlay/app/templates/index.html /app/app/templates/index.html
COPY overlay/plugins/alist_sync.py /app/plugins/alist_sync.py
