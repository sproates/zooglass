# Internal adapter storage support

Kafka and RabbitMQ share two transport-independent pieces, outside the ZooGlass
service and publication client:

| File                 | Owns                                                                                                                     |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| JournalDatabase.java | One local owner registry and file lock, SQLite WAL/FULL connection, serial transactions, rollback and failure poisoning. |
| TargetPolicy.java    | Bounded length-delimited encoding of required receipt targets.                                                           |
| adapter_artifacts.py | Shared preparation inventory and exact dependency-class verification.                                                    |
| artifacts.py         | Storage module's prepared-source/class manifest.                                                                         |

This is internal implementation support, not a public storage framework or SDK.
Each broker keeps its own schema and acknowledgement rules. Kafka offsets do not
appear in RabbitMQ's journal.

A single owner registry matters even within one JVM: opening and closing another
descriptor for an already locked POSIX file can release that process's lock.
The registry prevents the second open before it happens. Different processes still
use the file lock. This does not provide cross-host failover or network-filesystem
locking guarantees.

Prepare through either adapter's reactor. It compiles the publication client,
this module and that adapter without installing snapshots or building ZooGlass.
Adapter verification checks both this module's source/class manifest and the exact
classes in its copied dependency JAR. A source change requires explicit preparation.
