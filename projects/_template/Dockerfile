# Modelo para app Node (frontend Vite em web/, backend em server/).
# Node 24 (LTS). Para módulos nativos (better-sqlite3, sharp) use as versões
# com binário para Node 24 e mantenha a imagem glibc (slim, não alpine).
FROM node:24-slim AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM node:24-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production
COPY server/package*.json ./
RUN npm ci --omit=dev
COPY server/ ./
COPY --from=web /web/dist ./web/dist
# Sem root: o usuário node (uid 1000) é o mesmo dono de ./data no host.
RUN mkdir -p /app/data && chown -R node:node /app/data
USER node
EXPOSE 3000
CMD ["node", "index.js"]
