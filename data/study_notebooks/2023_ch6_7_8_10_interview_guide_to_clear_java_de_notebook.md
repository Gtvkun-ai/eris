# Sổ tay sống: 2023 Ch6 7 8 10 Interview Guide To Clear Java Developer Interview Contains 250+ Java, Spring Boot, Microservice Interview Questions

> **Cập nhật lúc:** 2026-12-17 19:24 · **Tổng trang nguồn:** 401 · **Nguồn:** `2023_Ch6_7_8_10_Interview_Guide To Clear Java Developer Interview_Contains 250+ Java, Spring-Boot, Microservice Interview Questions.pdf`

## 0. Hợp đồng học tập (Learning Contract)
- **Mục đích:** Phỏng vấn thực tập backend tuần sau
- **Hạn / Nhịp độ:** tuần sau · **Năng lượng:** `tired`
- **Nền tảng hiện có:** Core Java sơ sơ, Spring/Microservice gần như mới

## 1. Tầng Lõi (10% — Cần hiểu thật bản chất, không học vẹt)
### ⬜ 1. Spring IoC & Dependency Injection (Ch.6) *(Tr. 173-198)*
- **Cơn đau gốc (tại sao cần nó?):** Tự `new` object trực tiếp bên trong class khiến code bị dính chặt (tight coupling), đổi thư viện hay viết unit test đều phải sửa mã nguồn.
- **Bản chất cốt lõi:** Chuyển quyền tạo và nối object (DI) cho Spring Container (IoC) quản lý dưới dạng Bean; ưu tiên Constructor Injection để đảm bảo phụ thuộc bắt buộc và bất biến.
- **Bẫy hay bị vặn:** Nhầm lẫn giữa Field Injection (`@Autowired` trên biến) tiện lợi lúc code với chuẩn thiết kế tốt—phỏng vấn luôn chuộng Constructor Injection vì dễ test không cần Spring context và tránh lỗi NullPointerException.

### ⬜ 2. Spring Boot Entry Point & Auto-Configuration (Ch.7) *(Tr. 199-238)*
- **Cơn đau gốc (tại sao cần nó?):** Cấu hình Spring truyền thống đòi hỏi hàng đống file XML, tự khai báo server, datasource và quét component thủ công rất dễ sai.
- **Bản chất cốt lõi:** Dùng `@SpringBootApplication` gói gọn 3 việc (cấu hình, tự động cấu hình theo thư viện có sẵn trong classpath, và quét Bean bằng Component Scan) để chạy app ngay từ hàm `main()`.
- **Bẫy hay bị vặn:** Đặt class chính (`@SpringBootApplication`) ở sai package (như nằm sâu trong sub-package) làm Component Scan bỏ sót Controller/Service ở package ngang hàng.

### ⬜ 3. RESTful API & Idempotency (Ch.10) *(Tr. 266-271)*
- **Cơn đau gốc (tại sao cần nó?):** Thiết kế API tùy tiện (dùng GET/POST cho mọi thứ) khiến mạng chập chờn retry request gây tạo trùng đơn hàng hoặc trừ tiền hai lần.
- **Bản chất cốt lõi:** Dùng đúng ngữ nghĩa HTTP method (`GET`, `POST`, `PUT`, `DELETE`) và hiểu rõ tính bất biến (Idempotent): gọi lại nhiều lần cho kết quả trạng thái như một lần.
- **Bẫy hay bị vặn:** Trả lời sai rằng `POST` là idempotent—thực tế `PUT`, `DELETE`, `GET` mới là idempotent, còn `POST` tạo mới resource mỗi lần gọi nên không idempotent.

### ⬜ 4. Tư duy Microservice vs Monolith (Ch.8) *(Tr. 239-261)*
- **Cơn đau gốc (tại sao cần nó?):** Hệ thống Monolith phình to khiến cả team giẫm chân nhau, một lỗi nhỏ ở module phụ có thể đánh sập toàn bộ ứng dụng và khó scale từng phần.
- **Bản chất cốt lõi:** Tách hệ thống thành các dịch vụ nhỏ độc lập, mỗi service tự quản lý dữ liệu và deploy riêng dựa trên ranh giới nghiệp vụ.
- **Bẫy hay bị vặn:** Khen Microservice một chiều mà quên nhược điểm: thực tập sinh cần nói rõ đánh đổi về độ phức tạp mạng, debug phân tán và transaction khi tách service quá sớm.

## 2. Tầng Bản đồ & Bẫy cá nhân (20% — Nhìn qua để nối mạch)
| Mảng / Cặp so sánh | Điểm khác cốt lõi | Trang |
|---|---|---|
| Constructor vs Setter vs Field Injection | Constructor Injection cho dependency bắt buộc (immutable, dễ unit test); Setter Injection cho dependency tùy chọn; Field Injection ngắn gọn nhưng khó test và giấu phụ thuộc. | 173-185 |
| @Component vs @Service vs @Repository vs @Controller | Cả 4 đều đăng ký Bean vào Spring Container qua Component Scan; khác nhau ở tầng ngữ nghĩa (Service cho logic, Controller cho API, Repository có thêm dịch ngoại lệ database). | 199-238 |
| POST vs PUT (REST) | POST dùng để tạo mới resource (không idempotent, server sinh ID); PUT dùng để thay thế toàn bộ hoặc cập nhật tại URI đã biết (idempotent). | 266-271 |
| Monolith vs Microservice | Monolith: 1 codebase, 1 DB, dễ code/debug giai đoạn đầu nhưng khó scale lẻ. Microservice: nhiều service nhỏ giao tiếp qua mạng, scale độc lập nhưng tăng chi phí vận hành và đồng bộ dữ liệu. | 239-261 |
| Abstract Class vs Interface (OOP) | Abstract Class dùng cho quan hệ 'is-a' khi muốn chia sẻ trạng thái/code chung và có constructor; Interface dùng cho hành vi 'can-do', hỗ trợ đa kế thừa và contract cho DI. | 31-67 |

### Ghi chú rút gọn trong lúc học cùng Eris
- **[TRAP] Bẫy: Singleton bean KHÔNG tự động thread-safe** (`p1_l001`): Singleton bean = 1 instance dùng chung cho mọi thread. Thread-safe hay không phụ thuộc bean có state (field mutable) hay không, KHÔNG phải do scope singleton. Bean stateless (chỉ field final/không đổi, hoặc không field) thì an toàn. Bean có field mutable bị ghi trong request → race condition, cần local variable, ThreadLocal, hoặc đồng bộ hóa. Câu trả lời phỏng vấn: 'Singleton ≠ thread-safe; an toàn phụ thuộc vào state, không phải scope.'

## 3. Tầng Tra cứu (70% — KHÔNG CẦN ÉP NHỚ, cần thì lật đúng trang)
- **Ch.1 Giới thiệu bản thân & câu hỏi mở đầu** (Tr. 25-30) — Mẹo trả lời câu hỏi về task khó nhất đã từng làm và cách dẫn dắt câu chuyện dự án.
- **Ch.2 OOP & Ch.3 Core Java** (Tr. 31-145) — 4 tính chất OOP, JIT, các cách tạo object, class bất biến (immutable) và giới hạn tạo object.
- **Ch.4 Multithreading & Ch.14 Scenario-based** (Tr. 146-157, 341-351) — ThreadPool, connection pool, vòng đời thread và bài toán thiết kế tình huống (Custom HashMap 2GB).
- **Ch.5 Java 8, Ch.13 Stream API Coding & Ch.15 Java 8-21** (Tr. 158-172, 306-340, 352-387) — Lambda, Functional Interface, bài tập code Stream API (tìm trung bình số chẵn, sort, group) và các tính năng Java mới.
- **Ch.9 Memory Management & Ch.11 Design Pattern** (Tr. 262-265, 272-283) — Metaspace, cách tìm và sửa memory leak bằng profiler; Singleton (cách phá/chữa) và Builder pattern.
- **Ch.12 SQL/Database/Hibernate-JPA** (Tr. 284-305) — Truy vấn SQL thực chiến (lương cao thứ 5, xóa bản ghi trùng) và thiết kế bảng quan hệ Employee-Address.
- **Ch.16 Kafka & Ch.17 Docker/Kubernetes/JUnit** (Tr. 388-401) — Offset trong Kafka, so sánh Container vs VM, Pod trong Kubernetes và kiểm thử static method.
