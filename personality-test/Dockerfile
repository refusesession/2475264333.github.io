FROM python:3.12-slim

WORKDIR /app

# 先装依赖（利用 Docker 缓存，代码改动时不用重装依赖）
# -i 指定清华镜像源：容器内直连国外 PyPI 会被国内网络掐断，必须走国内源
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt

# 再拷代码
COPY main.py .
COPY questions_v2.py .
COPY static/ static/

ENV PORT=8000
EXPOSE 8000

CMD ["python", "main.py"]
