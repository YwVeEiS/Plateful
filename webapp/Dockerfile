# Web app image: builds the frontend and serves it with nginx.
# Build from the repo's main folder:  docker build -f webapp/Dockerfile -t plateful-webapp .
FROM node:22-alpine AS build
ARG VERSION=dev
ARG SOURCE_URL=https://github.com/YwVeEiS/Plateful
ENV VITE_APP_VERSION=$VERSION VITE_SOURCE_URL=$SOURCE_URL
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
# .gz next to the assets for nginx gzip_static
COPY webapp/compress-assets.mjs /tmp/
RUN node /tmp/compress-assets.mjs /src/dist/assets

FROM nginx:1.29-alpine
COPY --from=build /src/dist /usr/share/nginx/html
COPY webapp/default.conf webapp/run.sh /etc/nginx/conf.d/
CMD ["sh", "/etc/nginx/conf.d/run.sh"]
