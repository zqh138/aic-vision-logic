# 视觉识别服务镜像（Podman / Docker 通用）
#
# 构建（在 EPC1502 上，脱机环境请先 docker save / podman save 导入基础镜像）：
#     podman build --format docker -t vision-service:1.0 -f Containerfile .
#   注意：默认 OCI 格式会忽略 HEALTHCHECK（构建时有 warning）。要保留健康检查就加
#   --format docker；不关心健康检查时用默认即可，功能完全一致（已实测两种都能跑）。
# 运行（网络用 host，才能连到平台相机 5001 与 PLC 50050）：
#     podman run -d --name vision --network host \
#       -e CAM_HOST=127.0.0.1 -e CAM_PORT=5001 \
#       -e PLC_PORT=50050 -e SLOT_MAP=孔洞,污渍,划痕,破损 \
#       -v /opt/vision/received_images:/app/received_images:Z \
#       vision-service:1.0
# 看日志 / 停止：
#     podman logs -f vision
#     podman stop vision && podman rm vision
#
# 说明：本镜像只跑识别服务（比赛交付形态）。假平台、数据集生成、评估脚本属于开发工具，
# 不放进交付镜像，避免镜像臃肿（总决赛要提交容器镜像文件）。

FROM docker.io/library/python:3.12-slim

# 只装识别需要的依赖；用 headless 版 OpenCV，无 GUI/GTK 依赖
COPY requirements-vision.txt /app/requirements-vision.txt
RUN pip install --no-cache-dir -r /app/requirements-vision.txt

WORKDIR /app
COPY classifier.py vnp_defects.py vision_service.py /app/
COPY model/defect_cnn.npz /app/model/defect_cnn.npz

# 图片存档目录（比赛要求提交"视觉识别图集"，运行时挂载到宿主机便于取回）
RUN mkdir -p /app/received_images
VOLUME ["/app/received_images"]

# 服务端口：PLC 触发/回结果（与平台手册一致）
EXPOSE 50050

# 允许用环境变量覆盖全部配置（见 vision_service.py 顶部说明）
ENV PLC_HOST=0.0.0.0 \
    PLC_PORT=50050 \
    CAM_HOST=127.0.0.1 \
    CAM_PORT=5001 \
    TIMEOUT=15 \
    SLOT_MAP=孔洞,污渍,划痕,破损 \
    SAVE_DIR=/app/received_images \
    OVERFLOW=best \
    PYTHONUNBUFFERED=1

# 容器内自检（需 --format docker 构建才会生效）：能加载识别模型才算健康
HEALTHCHECK --interval=30s --timeout=20s --start-period=10s --retries=3 \
    CMD python -c "import classifier;print(classifier.load_model())" || exit 1

ENTRYPOINT ["python", "-u", "/app/vision_service.py"]
