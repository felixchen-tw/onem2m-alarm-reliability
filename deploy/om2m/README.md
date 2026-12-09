# 專案版 OM2M：只改「連續失敗不刪訂閱」

部署和主實驗都用這一版。它以上游 OM2M 1.4.1 為底（tag `1.4.1`，commit `da120910`），只改 `Notifier.java` 一處，就是 `no-delete-subscription.patch`。

## 為什麼要改

上游 1.4.1 的通知連續失敗超過門檻，就會把整個訂閱刪掉。門檻是 `config.ini` 的 `nbOfFailedNotificationsBeforeDeletion`，IN-CSE 設 3，實測在第 5 次失敗時刪除。
手機斷線久一點，訂閱就沒了，連上之後連新的告警都收不到。這個專題要比較的是「斷線期間漏掉的告警怎麼補回來」，訂閱被刪會把問題混在一起，所以保留訂閱。

課程 Lab 5 也改了這一處，但同時把通知的發送者改成管理者帳密（`Constants.ADMIN_REQUESTING_ENTITY`）。這樣每一則通知的 `X-M2M-Origin` 都帶著管理者帳密，送到手機上的 App。這一版**不採用**那一處修改：發送者維持原版的 `"/" + Constants.CSE_ID`。

## 改了什麼

- 註解掉 `deleteSubscription(sub.getResourceID());`。
- 原本緊接著印的 `Reach the limit of failed notifs --> delete subscription` 會讓人誤以為訂閱被刪了，改成 `Reach the limit of failed notifs (N) --> subscription kept: <訂閱 ID>`，等級從 ERROR 降為 WARN。

失敗次數照樣累積，通知一成功就歸零。不重送、不暫存這些行為都沒變。

## IN-CSE 和 MN-CSE 之間的通知怎麼放行

發送者維持原版，MN-CSE 的通知會帶 `X-M2M-Origin: /mn-cse`。IN-CSE 預設只認管理者，會回 `4103`。
做法跟課程的 `lab5_acp.py` 一樣：在 IN-CSE 上給收件的資源掛一個 ACP，`acor` 放 `/mn-cse`，`acop` 給 16（只有 NOTIFY）。課程的實驗量過，16 就夠了。

## 怎麼套用與編譯

需要 Java 8 和 Maven（這台用 OpenJDK 1.8.0_452、Maven 3.6.3）。

```bash
git clone https://eclipse.googlesource.com/om2m/org.eclipse.om2m om2m-src
cd om2m-src
git checkout 1.4.1
git apply /path/to/onem2m-alarm-reliability/deploy/om2m/no-delete-subscription.patch
export JAVA_HOME=/usr/lib/jvm/java-8-openjdk-amd64
mvn clean install -DskipTests=true
```

編好的 IN-CSE 在 `org.eclipse.om2m.site.in-cse/target/products/in-cse/linux/gtk/x86_64/`，MN-CSE 在 `org.eclipse.om2m.site.mn-cse/...` 的同樣位置。

確認有沒有改到，可以反組譯 core jar：

```bash
cd org.eclipse.om2m.site.in-cse/target/products/in-cse/linux/gtk/x86_64
mkdir /tmp/n && cd /tmp/n && jar xf "$OLDPWD"/plugins/org.eclipse.om2m.core_*.jar org/eclipse/om2m/core/notifier
javap -c -p -cp . 'org.eclipse.om2m.core.notifier.Notifier$NotificationWorker$1' | grep -c 'Notifier.access$2'   # 0：不再呼叫 deleteSubscription
```

## 部署前要改的設定

`configuration/config.ini` 裡這兩行是預設帳密，部署前一定要換成強密碼：

```
org.eclipse.om2m.adminRequestingEntity=admin:admin
org.eclipse.om2m.guestRequestingEntity=guest\:guest
```

新密碼只放在主機上或 `.env`，不進 git。OM2M 第一次啟動時會用這兩個值建立預設的 ACP，所以改完要用新的資料庫啟動一次（`dbReset=true` 或刪掉 `database/`），舊資料庫裡的 ACP 還是舊帳密。

本機行為實測用的是 `admin:admin`，只限本機，不對外。
