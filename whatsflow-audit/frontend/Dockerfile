# Stage 1: Build the React.js (Vite) production bundle using Node 24 Alpine.
# [Part: Multi-Stage Frontend Container Build]
FROM node:24-alpine AS builder

# Set working directory inside the build stage container.
WORKDIR /app

# Copy package manifests first to leverage Docker dependency caching.
COPY package.json package-lock.json ./

# Install exact dependencies deterministically via npm ci.
RUN npm ci

# Copy remaining React frontend source files.
COPY . .

# Compile optimized production static assets into /app/dist.
RUN npm run build

# Stage 2: Serve compiled static assets and proxy /api & /r via lightweight Nginx.
FROM nginx:1.27-alpine

# Replace default Nginx site config with our SPA fallback + Django reverse proxy config.
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy Vite build output from builder stage into Nginx web root.
COPY --from=builder /app/dist /usr/share/nginx/html

# Expose HTTP port 80 inside the container (mapped to host port 5173 in docker-compose.yml).
EXPOSE 80
