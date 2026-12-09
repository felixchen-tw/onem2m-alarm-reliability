# 專案版 OM2M 1.4.1：上游 tag 1.4.1 + no-delete-subscription.patch，IN-CSE 與 MN-CSE 同一個映像，
# 啟動時用環境變數 OM2M_ROLE=in|mn 選擇，帳密等設定由 entrypoint.sh 寫進 config.ini。
FROM maven:3.8-openjdk-8 AS build
RUN git clone --quiet --depth 1 --branch 1.4.1 https://eclipse.googlesource.com/om2m/org.eclipse.om2m /src
COPY no-delete-subscription.patch /tmp/
WORKDIR /src
RUN git apply /tmp/no-delete-subscription.patch
RUN --mount=type=cache,target=/root/.m2 mvn -q clean install -DskipTests=true
RUN mkdir /out && cp -r org.eclipse.om2m.site.in-cse/target/products/in-cse/linux/gtk/x86_64 /out/in \
 && cp -r org.eclipse.om2m.site.mn-cse/target/products/mn-cse/linux/gtk/x86_64 /out/mn \
 && cp -n /out/in/log4j.configuration /out/mn/  # MN 的產品少了這個檔，沒有它看不到日誌

FROM eclipse-temurin:8-jre
COPY --from=build /out /opt/om2m-dist
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh /opt/om2m-dist/*/start.sh
# 資料庫放這裡，掛 volume 保存；要用新帳密重新初始化就刪掉這個 volume
VOLUME /om2m/database
ENTRYPOINT ["/entrypoint.sh"]
