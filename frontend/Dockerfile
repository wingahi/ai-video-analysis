FROM node:22-alpine AS build

WORKDIR /app
COPY package.json ./
RUN npm install --no-audit --no-fund
COPY . .
# 统一入口前缀与 API 基路径（直连 18080 时由 nginx 转发到同一前缀）
ARG VITE_BASE=/video-analysis/
ARG VITE_API_BASE_URL=/video-analysis
ENV VITE_BASE=$VITE_BASE
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
