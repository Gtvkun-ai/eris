# Sổ tay sống: 2023 Ch6 7 8 10 Interview Guide To Clear Java Developer Interview Contains 250+ Java, Spring Boot, Microservice Interview Questions

> **Cập nhật lúc:** 2026-12-17 21:46 · **Tổng trang nguồn:** 401 · **Nguồn:** `2023_Ch6_7_8_10_Interview_Guide To Clear Java Developer Interview_Contains 250+ Java, Spring-Boot, Microservice Interview Questions.pdf`

## 0. Hợp đồng học tập (Learning Contract)
- **Mục đích:** Chưa chốt — Eris đang hỏi han người học
- **Hạn / Nhịp độ:** Linh hoạt · **Năng lượng:** `normal`
- **Nền tảng hiện có:** Đang thăm dò

## 1. Tầng Lõi (10% — Cần hiểu thật bản chất, không học vẹt)
### 🔥 1. IoC Container & Dependency Injection (Spring Framework) *(Tr. 173-198)*
- **Cơn đau gốc (tại sao cần nó?):** Khi ứng dụng lớn dần, các class tự khởi tạo (`new`) dependency bên trong nhau tạo ra sự phụ thuộc chặt chẽ (tight coupling), cực kỳ khó bảo trì, thay thế module và viết unit test.
- **Bản chất cốt lõi:** Đảo ngược quyền điều khiển (IoC): Spring Container nắm toàn quyền khởi tạo, quản lý vòng đời và tự động 'tiêm' (DI) các Bean vào nhau. Ưu tiên Constructor Injection để đảm bảo tính bất biến (immutable) và phát hiện sớm lỗi phụ thuộc vòng.
- **Bẫy hay bị vặn:** Chỉ nêu được định nghĩa DI mà không phân biệt được lợi thế thực tế giữa Constructor, Setter và Field Injection (đặc biệt là lý do giới chuyên môn khuyên tránh Field Injection `@Autowired`).

### ⬜ 2. Cơ chế tự động hóa của Spring Boot (`@SpringBootApplication` & Component Scan) *(Tr. 199-238)*
- **Cơn đau gốc (tại sao cần nó?):** Trong Spring truyền thống, để khởi động ứng dụng và đăng ký bean, developer phải cấu hình thủ công lặp đi lặp lại rất nhiều annotation rời rạc (@Configuration, @EnableAutoConfiguration, @ComponentScan) cũng như tự định nghĩa bean cho từng class component, dễ gây rối và mất thời g
- **Bản chất cốt lõi:** @SpringBootApplication đóng vai trò điểm khởi chạy (entry point) tất-cả-trong-một, kết hợp 3 annotation cốt lõi: @Configuration (đánh dấu class chứa định nghĩa bean), @EnableAutoConfiguration (tự động thêm bean dựa trên classpath và properties), và @ComponentScan (tự động quét các package để tìm và đăng ký các @Component và meta-annotatio
- **Bẫy hay bị vặn:** Nhầm lẫn rằng chỉ class có @SpringBootApplication mới gọi được SpringApplication.run() (thực tế có thể gọi từ bất kỳ class nào, nhưng đặt ở class chứa @SpringBootApplication là cách tiện lợi nhất để kích hoạt trọn bộ tự động hóa); hoặc quên

### ⬜ 3. Kiến trúc Microservice & Nguyên lý thiết kế *(Tr. 239-261)*
- **Cơn đau gốc (tại sao cần nó?):** Hệ thống nguyên khối (Monolith) khi phình to trở thành điểm lỗi duy nhất, khó mở rộng độc lập từng tính năng nóng (như thanh toán) và làm chậm chu kỳ deploy của cả team.
- **Bản chất cốt lõi:** Chia nhỏ hệ thống theo miền nghiệp vụ (bounded context) thành các dịch vụ độc lập, tự quản lý dữ liệu và có thể deploy/scale riêng lẻ, giao tiếp qua hợp đồng API rõ ràng.
- **Bẫy hay bị vặn:** Lạm dụng Microservice cho bài toán nhỏ mà không nhận diện được cái giá phải trả: độ trễ mạng, giao dịch phân tán (distributed transaction), và độ phức tạp khi debug/giám sát.

### ⬜ 4. Chuẩn thiết kế RESTful API & Tính Idempotent *(Tr. 266-271)*
- **Cơn đau gốc (tại sao cần nó?):** Nếu thiết kế API tùy tiện (dùng POST cho mọi thứ hoặc trả mã HTTP không nhất quán), client sẽ không biết cách xử lý lỗi mạng, dẫn đến tạo trùng lặp giao dịch khi retry.
- **Bản chất cốt lõi:** Tuân thủ đúng ngữ nghĩa HTTP methods (`GET`, `POST`, `PUT`, `DELETE`) và thiết kế tính bất biến kết quả (idempotency): gọi lặp lại cùng một yêu cầu `GET`/`PUT`/`DELETE` phải cho ra trạng thái hệ thống như nhau.
- **Bẫy hay bị vặn:** Không phân biệt được rạch ròi `POST` (tạo mới, không idempotent) với `PUT` (thay thế toàn bộ tài nguyên tại URI xác định, idempotent).

## 2. Tầng Bản đồ & Bẫy cá nhân (20% — Nhìn qua để nối mạch)
| Mảng / Cặp so sánh | Điểm khác cốt lõi | Trang |
|---|---|---|
| Spring Framework vs Spring Boot | Spring Framework cung cấp nền tảng lõi (IoC, DI, AOP) nhưng đòi hỏi cấu hình thủ công; Spring Boot là lớp tăng tốc đứng trên Spring với auto-configuration, starter dependencies và embedded server. | 173-238 |
| Monolith vs Microservice | Monolith đơn giản ở giai đoạn đầu (dễ deploy, dễ transaction nội bộ) nhưng khó scale cục bộ; Microservice linh hoạt mở rộng và độc lập công nghệ nhưng tăng chi phí vận hành phân tán. | 239-261 |
| HTTP POST vs PUT (Idempotency) | `POST` không idempotent (gửi lại nhiều lần có thể tạo nhiều bản ghi mới), trong khi `PUT` là idempotent (cập nhật/thay thế tại một định danh xác định nên kết quả cuối cùng không đổi). | 266-271 |
| Abstract Class vs Interface & Bản đồ Java 8+ | Nền tảng OOP (Ch.2) định hình cách thiết kế hợp đồng và tái sử dụng mã, sau đó tiến hóa trực tiếp lên Functional Interface và Lambda của Java 8 (Ch.5) vốn là xương sống cho nhiều API hiện đại của Spring. | 31-67, 158-172 |
| Container (Docker) vs Virtual Machine | VM ảo hóa phần cứng và mang theo cả hệ điều hành khách (nặng); Container chia sẻ nhân OS của host và cô lập tiến trình (nhẹ, khởi động nhanh), phù hợp để đóng gói và chạy các Microservice. | 396-401 |

## 3. Tầng Tra cứu (70% — KHÔNG CẦN ÉP NHỚ, cần thì lật đúng trang)
- **Ch.1 - Cách giới thiệu bản thân & trả lời câu hỏi mở đầu** (Tr. 25-30) — Kịch bản kể về bài toán khó đã giải quyết để mở màn phỏng vấn.
- **Ch.2 - Object Oriented Programming** (Tr. 31-67) — 4 tính chất OOP, constructor trong abstract class, abstraction và ưu điểm.
- **Ch.3 - Core Java** (Tr. 68-145) — JIT compiler, cách tạo object, thiết kế immutable class và giới hạn khởi tạo object.
- **Ch.4 - Multithreading** (Tr. 146-157) — Đa luồng, ThreadPool, connection pool và vòng đời của thread.
- **Ch.5 - Java 8** (Tr. 158-172) — Tính năng Java 8/11, lambda expressions, thay đổi trong interface và Functional Interface.
- **Ch.9 - Memory Management in Java** (Tr. 262-265) — Meta-Space, memory leak và cách dùng profiler để dò tìm, khắc phục.
- **Ch.11 - Design Pattern & System Design** (Tr. 272-283) — Singleton (cách phá và cách phòng chống) cùng Builder design pattern.
- **Ch.12 - SQL / Database / Hibernate-JPA** (Tr. 284-305) — Truy vấn SQL tìm lương cao thứ 5, xóa bản ghi trùng và thiết kế bảng Employee - Address.
- **Ch.13 - Coding Java 8 Stream API** (Tr. 306-340) — Bài tập thực hành tính trung bình số chẵn, sắp xếp và nhóm dữ liệu bằng Stream API.
- **Ch.14 - Scenario-based (Thread-Pool & Custom HashMap)** (Tr. 341-351) — Câu hỏi tình huống thực tế như thiết kế custom HashMap dung lượng 2GB.
- **Ch.15 - Tính năng Java từ Java 8 đến Java 21** (Tr. 352-387) — Tổng hợp các cập nhật ngôn ngữ Java qua các phiên bản.
- **Ch.16 - Kafka** (Tr. 388-395) — Lưu trữ dữ liệu từ Kafka topic, offset, consumer offset và cấu hình cơ bản.
- **Ch.17 - Miscellaneous (Kubernetes / Docker / JUnit)** (Tr. 396-401) — So sánh Container vs VM, Pod trong Kubernetes và viết JUnit cho static method.
