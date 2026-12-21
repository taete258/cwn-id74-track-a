FROM node:22-alpine
WORKDIR /app
COPY package.json server.js ./
ENV PORT=8101
EXPOSE 8101 8201
USER node
CMD ["node", "server.js"]
