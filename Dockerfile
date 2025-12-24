FROM python:3.6
ENV PYTHONUNBUFFERED 1

RUN mkdir -p /sandbox/gistandard
WORKDIR /sandbox/gistandard
ADD . /sandbox/gistandard
RUN sed -i 's@deb.debian.org@mirrors.aliyun.com@g; s@security.debian.org@mirrors.aliyun.com@g' /etc/apt/sources.list \
    && apt-get clean \
    && apt-get update \
    && apt-get -y install nginx default-libmysqlclient-dev gcc \
    && rm -rf /var/lib/apt/lists/*
RUN pip install -i https://mirrors.aliyun.com/pypi/simple uwsgi "mysqlclient==1.3.14" \
    && pip install -i https://mirrors.aliyun.com/pypi/simple -r requirements
