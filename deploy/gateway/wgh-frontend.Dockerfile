# 统一入口专用：基于 wgh-rag-system 前端的派生镜像（只读源码，不改其仓库）。
#
# 构建时把基路径改为 /rag-system/、API 前缀改为 /rag-system/api，
# 由入口网关按 /rag-system/ 前缀转发（转发时去掉前缀）。
#
# 构建：
#   docker build -f deploy/gateway/wgh-frontend.Dockerfile \
#     -t aiva-wgh-ui:gateway /Users/joe.wen/Desktop/ai-code/wgh-rag-system/rag-frontend

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN sed -i "s#export default defineConfig({#export default defineConfig({\n  base: '/rag-system/',#" vite.config.js \
 && sed -i "s#createWebHistory()#createWebHistory('/rag-system/')#" src/router/index.js \
 && sed -i "s#baseURL: '/api'#baseURL: '/rag-system/api'#" src/utils/request.js \
 && sed -i 's#`/api/#`/rag-system/api/#g' src/api/index.js \
 && grep -q "base: '/rag-system/'" vite.config.js \
 && grep -q "createWebHistory('/rag-system/')" src/router/index.js \
 && grep -q "/rag-system/api" src/utils/request.js \
 && grep -q '`/rag-system/api/' src/api/index.js
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
